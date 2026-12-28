"""Background Supervisor API. A fenced attempt owns all writes until paused."""

import json
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException
from sqlalchemy import select, update
from starlette.responses import StreamingResponse

from app.agent.supervisor import READ_TOOLS, Supervisor, SupervisorRequest
from app.agent.supervisor_state import SupervisorRun as Run
from app.core.db import SessionLocal

router = APIRouter(prefix="/supervisor")
ACTIVE = ("planning", "executing", "synthesizing")


def now():
    return datetime.now(UTC).isoformat()


def read(key):
    with SessionLocal() as db:
        row = db.get(Run, key)
        if not row:
            raise HTTPException(404, "Supervisor run not found")
        return row


def view(row):
    return {
        **row.snapshot,
        "id": row.id,
        "task": row.request["task"],
        "attempt": row.attempt,
        "status": row.status,
        "updated": row.updated,
        "verify": row.request["verify"],
    }


def save(key, expected_attempt, states, **values):
    with SessionLocal.begin() as db:
        return (
            db.execute(
                update(Run)
                .where(Run.id == key, Run.attempt == expected_attempt, Run.status.in_(states))
                .values(updated=now(), **values)
            ).rowcount
            == 1
        )


class Interrupted(Exception):
    pass


def execute(key, attempt):
    from app.api.routes.llm import get_gateway

    row = read(key)
    if row.attempt != attempt or row.status not in ACTIVE:
        return
    snapshot = row.snapshot
    previous = None

    def checkpoint(phase, plan, workers, active):
        nonlocal snapshot, previous
        marker = (phase, tuple(workers), tuple(active))
        if marker == previous:
            current = read(key)
            if current.attempt != attempt or current.status not in ACTIVE:
                raise Interrupted
            return
        previous = marker
        snapshot = {"plan": plan.model_dump(mode="json"), "workers": dict(workers), "active": active}
        if not save(key, attempt, ACTIVE, status=phase, snapshot=snapshot):
            raise Interrupted

    try:
        req = SupervisorRequest.model_validate({**row.request, "plan": snapshot.get("plan")})
        completed = {k: v for k, v in snapshot.get("workers", {}).items() if v["status"] == "completed"}
        report = Supervisor(get_gateway).run(
            req, checkpoint=checkpoint, completed=completed, replan_context=snapshot.get("prior_attempt")
        )
        save(key, attempt, ACTIVE, status=report["status"], snapshot=report)
    except Interrupted:
        return
    except Exception as exc:
        save(key, attempt, ACTIVE, status="failed", snapshot={**snapshot, "active": [], "error": type(exc).__name__})


@router.get("/tools")
def tools():
    return sorted(READ_TOOLS)


@router.post("/runs", status_code=202)
def start(req: SupervisorRequest, background: BackgroundTasks):
    row = Run(
        id=uuid4().hex,
        status="planning",
        attempt=1,
        updated=now(),
        request=req.model_dump(mode="json"),
        snapshot={"plan": req.plan.model_dump(mode="json") if req.plan else None, "workers": {}},
    )
    with SessionLocal.begin() as db:
        db.add(row)
    background.add_task(execute, row.id, 1)
    return view(row)


@router.get("/runs")
def recent():
    with SessionLocal() as db:
        rows = db.scalars(select(Run).order_by(Run.updated.desc()).limit(30))
        return [{"id": r.id, "task": r.request["task"], "status": r.status, "updated": r.updated} for r in rows]


@router.get("/runs/{key}")
def detail(key: str):
    return view(read(key))


@router.post("/runs/{key}/pause")
def pause(key: str):
    row = read(key)
    if not save(key, row.attempt, ACTIVE, status="paused"):
        raise HTTPException(409, "Run is not active")
    return detail(key)


@router.post("/runs/{key}/resume", status_code=202)
def resume(key: str, background: BackgroundTasks, replan: bool = False):
    row = read(key)
    snap = row.snapshot
    if replan:
        snap = {
            "workers": {},
            "prior_attempt": {
                "plan": snap.get("plan"),
                "outcomes": {
                    k: {"status": v["status"], "error": v.get("error"), "verification": v.get("verification")}
                    for k, v in snap["workers"].items()
                },
            },
        }
    else:
        snap = {
            **snap,
            "active": [],
            "error": None,
            "workers": {k: v for k, v in snap["workers"].items() if v["status"] == "completed"},
        }
    attempt = row.attempt + 1
    if not save(
        key, row.attempt, ("paused", "failed", "incomplete"), attempt=attempt, status="planning", snapshot=snap
    ):
        raise HTTPException(409, "Run is not resumable")
    background.add_task(execute, key, attempt)
    return detail(key)


@router.get("/runs/{key}/events")
def events(key: str):
    import asyncio

    from starlette.concurrency import run_in_threadpool

    read(key)

    async def snapshots():
        last = None
        while True:
            row = await run_in_threadpool(read, key)
            if row.updated != last:
                yield "data: " + json.dumps(view(row), ensure_ascii=False) + "\n\n"
                last = row.updated
            if row.status not in ACTIVE:
                break
            await asyncio.sleep(1)

    return StreamingResponse(
        snapshots(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )
