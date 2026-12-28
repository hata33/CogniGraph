"""Agent Runtime API：run / stream / resume / trace / checkpoints / 回放。

V0.8 M1.1：Runtime/Guard/RunConfig 的构建统一走 app.agent.factory——
/run 与 /stream 契约一致（同参数必同行为），resume 从 AgentRun.config 完整还原配置。
SSE 的执行线程使用独立 DB Session（SQLAlchemy Session 非线程安全，也不能在
客户端断开后被请求作用域关闭）。
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.agent.checkpoint import AgentCheckpoint, AgentEvent, AgentRun
from app.agent.factory import build_runtime, request_to_config
from app.agent.runtime import RunConfig
from app.agent.supervisor import Supervisor, SupervisorRequest
from app.api.routes.supervisor_runs import router as supervisor_runs
from app.core.db import SessionLocal, get_db
from app.llm.gateway import LLMError
from app.llm.router import NoModelAvailable

router = APIRouter(prefix="/api/agent", tags=["agent"])
router.include_router(supervisor_runs)


class RunRequest(BaseModel):
    task: str = Field(min_length=1)
    max_iterations: int = Field(10, ge=1, le=50)
    token_budget: int = Field(50_000, ge=1_000)
    tool_allowlist: set[str] | None = None  # None=全部；空集=全禁
    tool_tags: set[str] | None = None
    tool_auto: bool = False
    max_tools: int = Field(8, ge=1, le=50)
    idempotency: bool = True
    temperature: float = Field(0.2, ge=0, le=2)
    ontology_version_id: int | None = None
    plan_first: bool = False
    skill: str | None = None
    context_budget: int = Field(12_000, ge=2_000)
    keep_recent: int = Field(6, ge=0, le=50)


# /stream 与 /run 同契约：相同请求参数必然产生相同执行语义（M1.1 核心修复点）
StreamRunRequest = RunRequest


class ResumeRequest(BaseModel):
    approved: bool
    by: str | None = None
    note: str | None = None


@router.post("/supervisor")
def supervise(req: SupervisorRequest):
    """自动规划或执行指定的多 Agent 任务图，独立验收并汇总各成员的成果。"""
    from app.api.routes.llm import get_gateway

    try:
        return Supervisor(get_gateway).run(req)
    except NoModelAvailable as e:
        raise HTTPException(503, str(e)) from e
    except (LLMError, ValueError) as e:
        raise HTTPException(502, str(e)) from e


@router.post("/run")
def run(req: RunRequest, db: Session = Depends(get_db)):
    cfg = request_to_config(req)
    rt = build_runtime(db, cfg)
    try:
        result = rt.run(req.task, config=cfg, db=db)
    except NoModelAvailable as e:
        raise HTTPException(503, str(e)) from e
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return result.to_dict()


@router.post("/runs/{run_id}/resume")
def resume(run_id: str, req: ResumeRequest, db: Session = Depends(get_db)):
    row = db.query(AgentRun).filter(AgentRun.run_id == run_id).first()
    if not row:
        raise HTTPException(404, f"run {run_id} not found")
    # 完整还原原配置：guards / registry（ontology_version_id）/ 上下文参数全部按 run 时快照
    cfg = RunConfig.from_persist(row.config) if row.config else RunConfig()
    rt = build_runtime(db, cfg)
    try:
        result = rt.resume(run_id, approved=req.approved, by=req.by, note=req.note, db=db, config=cfg)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e
    return result.to_dict()


@router.post("/stream")
async def stream_run(body: StreamRunRequest):
    """SSE 实时执行：事件在执行过程中逐条推送（run_started → … → run_final）。

    与 /run 同契约（同一 RunRequest → 同一 RunConfig → 同一 Guard 链）。
    执行在独立线程 + 独立 Session 中进行：客户端断开不中断执行，
    请求作用域的 Session 不会被后台线程触碰。
    """
    import asyncio
    import json as json_mod
    from concurrent.futures import ThreadPoolExecutor

    from fastapi.responses import StreamingResponse

    from app.agent.events import QueueSink

    cfg = request_to_config(body)
    sink = QueueSink()

    def _execute():
        session = SessionLocal()
        try:
            rt = build_runtime(session, cfg, sink=sink)
            return rt.run(body.task, config=cfg, db=session)
        finally:
            session.close()

    pool = ThreadPoolExecutor(max_workers=1)
    loop = asyncio.get_running_loop()
    fut = loop.run_in_executor(pool, _execute)

    async def gen():
        yield "event: open\ndata: {}\n\n"
        while True:
            for e in sink.drain():
                yield f"event: {e.type}\ndata: {json_mod.dumps(e.to_dict(), ensure_ascii=False, default=str)}\n\n"
            if fut.done():
                try:
                    final = fut.result()
                    payload = {
                        "run_id": final.state.run_id,
                        "status": final.status,
                        "final_content": final.final_content,
                    }
                except Exception as e:  # noqa: BLE001
                    payload = {"error": str(e)}
                yield f"event: run_final\ndata: {json_mod.dumps(payload, ensure_ascii=False)}\n\n"
                pool.shutdown(wait=False)
                break
            await asyncio.sleep(0.1)

    return StreamingResponse(
        gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


@router.get("/tools")
def list_tools(db: Session = Depends(get_db)):
    from app.agent.builtin_tools import default_registry

    reg = default_registry(db)
    return {"tools": reg.schemas()}


@router.get("/runs")
def list_runs(status: str | None = Query(None), limit: int = 50, db: Session = Depends(get_db)):
    q = db.query(AgentRun).order_by(AgentRun.id.desc())
    if status:
        q = q.filter(AgentRun.status == status)
    rows = q.limit(min(limit, 200)).all()
    return {"runs": [_run_dict(r) for r in rows]}


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    row = db.query(AgentRun).filter(AgentRun.run_id == run_id).first()
    if not row:
        raise HTTPException(404, "run not found")
    return _run_dict(row)


@router.get("/runs/{run_id}/events")
def get_events(run_id: str, db: Session = Depends(get_db)):
    """完整事件轨迹。Trace Viewer 的数据源。"""
    if not db.query(AgentRun.id).filter(AgentRun.run_id == run_id).first():
        raise HTTPException(404, "run not found")
    rows = db.query(AgentEvent).filter(AgentEvent.run_id == run_id).order_by(AgentEvent.seq).all()
    return {
        "run_id": run_id,
        "events": [
            {
                "seq": r.seq,
                "type": r.type,
                "iteration": r.iteration,
                "parent": r.parent,
                "data": r.data,
                "duration_ms": r.duration_ms,
                "ts": r.ts.isoformat() if r.ts else None,
            }
            for r in rows
        ],
    }


@router.get("/runs/{run_id}/checkpoints")
def list_checkpoints(run_id: str, db: Session = Depends(get_db)):
    rows = db.query(AgentCheckpoint).filter(AgentCheckpoint.run_id == run_id).order_by(AgentCheckpoint.iteration).all()
    return {
        "checkpoints": [
            {
                "iteration": r.iteration,
                "status": r.status,
                "reason": r.reason,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.get("/runs/{run_id}/checkpoints/{iteration}")
def get_checkpoint(run_id: str, iteration: int, db: Session = Depends(get_db)):
    """回放：第 N 轮时 Agent 看到的完整状态（messages / scratchpad / usage）。"""
    cp = db.get(AgentCheckpoint, (run_id, iteration))
    if not cp:
        raise HTTPException(404, "checkpoint not found")
    return {"iteration": cp.iteration, "status": cp.status, "reason": cp.reason, "state": cp.state}


@router.get("/runs/{run_id}/context/{iteration}")
def get_context(run_id: str, iteration: int, db: Session = Depends(get_db)):
    """Context Inspector：第 N 轮模型实际看到的上下文组成（工具、分段 token、压缩动作）。"""
    cp = db.get(AgentCheckpoint, (run_id, iteration))
    if not cp:
        # 最后一轮可能还没 checkpoint（等待审批时已存），退而取最新
        cp = (
            db.query(AgentCheckpoint)
            .filter(AgentCheckpoint.run_id == run_id)
            .order_by(AgentCheckpoint.iteration.desc())
            .first()
        )
    if not cp:
        raise HTTPException(404, "no checkpoint for run")
    snapshots = (cp.state or {}).get("context_snapshots", {})
    if str(iteration) not in snapshots:
        raise HTTPException(404, f"no context snapshot for iteration {iteration}")
    return {"run_id": run_id, "iteration": iteration, "context": snapshots[str(iteration)]}


def _run_dict(r: AgentRun) -> dict:
    return {
        "run_id": r.run_id,
        "task": r.task,
        "agent_name": r.agent_name,
        "status": r.status,
        "iteration": r.iteration,
        "final_content": r.final_content,
        "error": r.error,
        "usage": r.usage,
        "config": r.config,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }
