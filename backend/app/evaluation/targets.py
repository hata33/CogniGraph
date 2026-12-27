"""被测对象（Target）适配器：把 RAG / Agent / 纯函数包装成统一协议。

协议：target.run(case_input) -> (output, trace, latency_ms)
评估系统只认这个三元组，所以能独立运行、能接其他项目（实现同样的协议即可）。
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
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


# ---------- LightRAG（V0.8 M4.1） ----------


class LightRAGTarget(Target):
    """LightRAG 检索目标（实验 A 图谱侧）。config: mode / top_k / index_name。

    output = 检索到的证据文本列表（与 RagTarget 的 chunk_id 列表不同——LightRAG
    不映射 native chunk，对照实验统一比较"内容 + 来源"维度）；
    trace = chunks / entities / relations / references（供归因与人工分析）。
    """

    type = "lightrag"

    def __init__(self, db: Session, config: dict[str, Any] | None = None) -> None:
        self.db = db
        self.config = config or {}

    def run(self, case_input: Any) -> TargetOutput:
        from app.rag.unified import LightRAGRetriever, RetrievalRequest

        req = RetrievalRequest(
            query=str(case_input),
            provider="lightrag",
            mode=self.config.get("mode", "hybrid"),
            top_k=self.config.get("top_k", 5),
            index_name=self.config.get("index_name", "default"),
            only_context=True,
        )
        r = LightRAGRetriever(self.db).retrieve(req)
        output = [h.content for h in r.hits]
        return TargetOutput(
            output=output,
            trace={
                "mode": r.mode,
                "chunks": output,
                "hits": [{"content": h.content, "source": h.source} for h in r.hits],
                "entities": r.entities or [],
                "relations": r.relations or [],
                "sources": r.sources,
                "warnings": r.warnings,
                "latency_ms": r.latency_ms,
            },
            latency_ms=r.latency_ms,
            error=(r.warnings[0] if r.warnings and "failed" in r.warnings[0] else None),
        )


class UnifiedRetrievalTarget(Target):
    """统一检索目标：provider 可配（native/lightrag），同一 Target 语义跑实验 A。"""

    type = "unified"

    def __init__(self, db: Session, config: dict[str, Any] | None = None) -> None:
        self.db = db
        self.config = config or {}

    def run(self, case_input: Any) -> TargetOutput:
        from app.rag.unified import RetrievalRequest, retrieve

        req = RetrievalRequest(
            query=str(case_input),
            provider=self.config.get("provider", "native"),
            mode=self.config.get("mode", "hybrid"),
            top_k=self.config.get("top_k", 5),
            candidate_k=self.config.get("candidate_k"),
            index_name=self.config.get("index_name", "default"),
            category=self.config.get("category"),
            rerank=self.config.get("rerank", False),
            rewrite=self.config.get("rewrite", False),
            only_context=True,
        )
        r = retrieve(self.db, req)
        return TargetOutput(
            output=[h.content for h in r.hits],
            trace={
                "provider": r.provider,
                "mode": r.mode,
                "hits": [asdict(h) for h in r.hits],
                "sources": r.sources,
                "entities": r.entities or [],
                "relations": r.relations or [],
                "warnings": r.warnings,
            },
            latency_ms=r.latency_ms,
            error=(r.warnings[0] if r.warnings and "failed" in r.warnings[0] else None),
        )


TARGET_TYPES: dict[str, type[Target]] = {
    "function": FunctionTarget,
    "rag": RagTarget,
    "agent": AgentTarget,
    "lightrag": LightRAGTarget,
    "unified": UnifiedRetrievalTarget,
}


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
