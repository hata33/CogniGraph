"""被测对象（Target）适配器：把 RAG / Agent / 纯函数包装成统一协议。

协议：target.run(case_input) -> (output, trace, latency_ms)
评估系统只认这个三元组，所以能独立运行、能接其他项目（实现同样的协议即可）。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session


@dataclass
class TargetOutput:
    output: Any
    trace: dict[str, Any] = field(default_factory=dict)
    latency_ms: int = 0
    error: str | None = None


class TargetError(RuntimeError):
    pass


class Target:
    type: str = "base"

    def run(self, case_input: Any) -> TargetOutput:
        raise NotImplementedError


# ---------- function ----------


class FunctionTarget(Target):
    """纯函数：input 直接作为参数调用。分类 / 抽取 / 规则等。"""

    type = "function"

    def __init__(self, fn: Callable[[Any], Any]) -> None:
        self.fn = fn

    def run(self, case_input: Any) -> TargetOutput:
        t0 = time.perf_counter()
        try:
            out = self.fn(case_input)
            err = None
        except Exception as e:  # noqa: BLE001 — 失败也是结果，交给评估器
            out, err = None, f"{type(e).__name__}: {e}"
        return TargetOutput(output=out, trace={}, latency_ms=int((time.perf_counter() - t0) * 1000), error=err)


# ---------- RAG ----------


class RagTarget(Target):
    """检索目标。config: mode / top_k / category / index_name / rerank。
    output = 命中 chunk_id 列表（对照 expected）；trace = RetrievalTrace。"""

    type = "rag"

    def __init__(self, db: Session, config: dict[str, Any] | None = None) -> None:

        self.db = db
        self.config = config or {}

    def run(self, case_input: Any) -> TargetOutput:
        from app.rag.service import search

        t0 = time.perf_counter()
        r = search(
            self.db,
            str(case_input),
            mode=self.config.get("mode", "hybrid"),
            top_k=self.config.get("top_k", 5),
            category=self.config.get("category"),
            index_name=self.config.get("index_name", "default"),
            rerank=self.config.get("rerank", True),
            with_context=False,
        )
        latency = int((time.perf_counter() - t0) * 1000)
        output = [h["chunk_id"] for h in r["hits"]]
        return TargetOutput(output=output, trace=r["trace"] | {"hits": r["hits"]}, latency_ms=latency)


# ---------- Agent ----------


class AgentTarget(Target):
    """Agent 目标。config: task 模板（{input} 占位）/ max_iterations / tool_tags / allowlist。
    output = final_content；trace = 事件摘要 + iterations。需要模型密钥，没配会抛 TargetError。

    V0.8 M1.1：走 app.agent.factory 统一构建——allowlist 现在既过滤展示也限制执行权限，
    guards 与 RunConfig 同源，行为与 /api/agent/run 一致。
    """

    type = "agent"

    def __init__(self, db: Session, config: dict[str, Any] | None = None) -> None:
        self.db = db
        self.config = config or {}

    def run(self, case_input: Any) -> TargetOutput:
        from app.agent.checkpoint import DBCheckpointStore
        from app.agent.factory import build_guard_chain, build_registry
        from app.agent.runtime import AgentRuntime, RunConfig
        from app.api.routes.llm import get_gateway
        from app.llm.router import NoModelAvailable

        c = self.config
        task = (c.get("task_template") or "{input}").format(input=case_input)
        rc = RunConfig(
            task="agent",
            max_iterations=c.get("max_iterations", 6),
            token_budget=c.get("token_budget", 20_000),
            tool_tags=set(c["tool_tags"]) if c.get("tool_tags") else None,
            tool_allowlist=set(c["tool_allowlist"]) if c.get("tool_allowlist") else None,
            temperature=c.get("temperature", 0.2),
            ontology_version_id=c.get("ontology_version_id"),
            idempotency=c.get("idempotency", True),
        ).normalized()
        rt = AgentRuntime(
            get_gateway(),
            build_registry(self.db, rc),
            guards=build_guard_chain(rc),
            checkpoint=DBCheckpointStore(self.db),
            agent_name="eval",
        )
        try:
            result = rt.run(task, config=rc, db=self.db)
        except NoModelAvailable as e:
            raise TargetError(f"no model available: {e}") from e
        events = [{"type": e["type"], "iteration": e.get("iteration"), "data": e.get("data")} for e in result.events]
        return TargetOutput(
            output=result.final_content,
            trace={
                "events": events,
                "iterations": result.state.iteration,
                "status": result.status,
                "usage": result.state.usage.__dict__,
            },
            latency_ms=sum(e.get("duration_ms") or 0 for e in result.events),
            error=result.state.error,
        )


TARGET_TYPES: dict[str, type[Target]] = {"function": FunctionTarget, "rag": RagTarget, "agent": AgentTarget}


def create_target(target_type: str, db: Session | None, config: dict[str, Any] | None) -> Target:
    cls = TARGET_TYPES.get(target_type)
    if not cls:
        raise TargetError(f"unknown target type: {target_type}. available: {sorted(TARGET_TYPES)}")
    if cls is FunctionTarget:
        fn = (config or {}).get("fn")
        if not callable(fn):
            raise TargetError("function target requires config.fn callable")
        return FunctionTarget(fn)
    return cls(db, config)  # type: ignore[arg-type]
