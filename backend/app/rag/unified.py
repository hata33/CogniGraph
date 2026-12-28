"""统一检索抽象：Native 与 LightRAG 走同一协议。

设计（docs/11-v08-iteration.md §4）：只做协议层，不动算法——BM25/Vector/RRF
纯函数原样保留在 retriever.py，LightRAG 走 Provider 适配。

字段诚实原则：LightRAG 不回填的字段为 None（不做假 chunk_id / 假分数 / 假引用）。
可比范围：
- 纯检索对照：两边都能给出"内容 + 来源"，可比召回内容与来源，不可比分数
  （native 是 RRF 融合分，LightRAG 是内部权重，量纲不同）；
- 完整问答对照：native 无生成能力（answer=None），只有 LightRAG 有 answer。
"""

from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from sqlalchemy.orm import Session

_PROVIDER_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


@dataclass
class RetrievalRequest:
    query: str
    provider: str = "native"  # native / lightrag
    mode: str = "hybrid"  # native: bm25/vector/hybrid；lightrag: naive/local/global/hybrid/mix
    top_k: int = 5
    candidate_k: int | None = None  # native 融合前每路召回数（None=服务默认）
    index_name: str = "default"
    # 过滤：native 支持；LightRAG 1.5.9 查询不支持元数据过滤 → 记 warning
    category: str | None = None
    document_id: int | None = None
    rerank: bool | str = True
    rewrite: bool = False
    only_context: bool = False  # True=只检索不生成（native 恒为检索，LightRAG 不调生成 LLM）
    trace_enabled: bool = True


@dataclass
class UnifiedHit:
    """跨引擎可比较的最小命中结构。native 回填可靠 id；LightRAG 只有内容与来源。"""

    content: str
    source: str | None = None  # 来源标识：native=filename，LightRAG=file_path/reference
    score: float | None = None  # 量纲随 provider 不同，仅同引擎内可比
    chunk_id: int | None = None  # 仅 native：可靠映射到原始 chunk
    document_id: int | None = None  # 仅 native
    rank_scores: dict[str, float] = field(default_factory=dict)  # 仅 native：各路原始分
    reference_id: str | None = None  # 仅 LightRAG：引用编号


@dataclass
class RetrievalResult:
    query: str
    provider: str
    mode: str
    hits: list[UnifiedHit]
    context: str | None = None
    answer: str | None = None  # 仅 LightRAG 且 only_context=False
    sources: list[str] = field(default_factory=list)
    entities: list[dict[str, Any]] | None = None  # 仅 LightRAG（aquery_data）
    relations: list[dict[str, Any]] | None = None  # 仅 LightRAG（aquery_data）
    latency_ms: int = 0
    token_usage: dict[str, Any] | None = None  # 仅在真实计量可得时回填
    trace: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


class RetrieverProtocol(Protocol):
    name: str

    def retrieve(self, request: RetrievalRequest) -> RetrievalResult: ...


class RetrieverRegistry:
    """Provider 注册表。名称受 _PROVIDER_NAME 约束（防路径/注入）。"""

    def __init__(self) -> None:
        self._providers: dict[str, RetrieverProtocol] = {}

    def register(self, provider: RetrieverProtocol) -> None:
        if not _PROVIDER_NAME.match(provider.name):
            raise ValueError(f"invalid provider name: {provider.name!r}")
        self._providers[provider.name] = provider

    def get(self, name: str) -> RetrieverProtocol:
        if name not in self._providers:
            raise LookupError(f"unknown retriever provider: {name}. available: {sorted(self._providers)}")
        return self._providers[name]

    def names(self) -> list[str]:
        return sorted(self._providers)


class NativeRetriever:
    """自研 RAG：BM25 / Vector / Hybrid + RRF + 可选 rerank / LLM 改写。"""

    name = "native"

    def __init__(self, db: Session) -> None:
        self.db = db

    def retrieve(self, req: RetrievalRequest) -> RetrievalResult:
        from app.rag import service as svc

        t0 = time.perf_counter()
        r = svc.search(
            self.db,
            req.query,
            mode=req.mode,
            top_k=req.top_k,
            candidate_k=req.candidate_k,
            category=req.category,
            document_id=req.document_id,
            rerank=req.rerank,
            rewrite=req.rewrite,
            index_name=req.index_name,
            with_context=not req.only_context,
        )
        hits = [
            UnifiedHit(
                content=h["content"],
                source=h["filename"],
                score=h["score"],
                chunk_id=h["chunk_id"],
                document_id=h["document_id"],
                rank_scores=h.get("rank_scores") or {},
            )
            for h in r["hits"]
        ]
        return RetrievalResult(
            query=req.query,
            provider=self.name,
            mode=req.mode,
            hits=hits,
            context=r.get("context"),
            sources=sorted({h.source for h in hits if h.source}),
            latency_ms=int((time.perf_counter() - t0) * 1000),
            trace=r.get("trace") or {},
            warnings=[],
        )


class LightRAGRetriever:
    """GraphRAG：LightRAG naive/local/global/hybrid/mix。

    only_context=True → aquery_data：结构化 chunks/entities/relationships/references，
    不消耗生成 LLM；only_context=False → aquery：完整回答（answer），实体关系不可得。
    无密钥时 LightRAG 管道抛错 → warnings 记录并返回空命中（不伪造）。
    """

    name = "lightrag"
    LIGHTRAG_MODES = {"naive", "local", "global", "hybrid", "mix"}

    def __init__(self, db: Session | None = None) -> None:
        self.db = db

    def retrieve(self, req: RetrievalRequest) -> RetrievalResult:
        from app.rag import lightrag_bridge as bridge

        warnings: list[str] = []
        if req.category or req.document_id:
            warnings.append("lightrag 1.5.9 查询不支持元数据过滤，filters 已忽略")
        result = RetrievalResult(
            query=req.query,
            provider=self.name,
            mode=req.mode,
            hits=[],
            sources=[],
            latency_ms=0,
            trace={"index_name": req.index_name},
            warnings=warnings,
        )
        t0 = time.perf_counter()
        try:
            rag = bridge.get_lightrag(req.index_name)
            if req.only_context:
                data = bridge.run_sync(bridge.query_data(rag, req.query, mode=req.mode, top_k=req.top_k))
                result.hits = [
                    UnifiedHit(
                        content=c.get("content") or "",
                        source=c.get("file_path"),
                        reference_id=c.get("reference_id"),
                    )
                    for c in data.get("chunks") or []
                ]
                result.entities = data.get("entities") or []
                result.relations = data.get("relationships") or []
                result.sources = sorted(
                    {ref.get("file_path") for ref in data.get("references") or [] if ref.get("file_path")}
                )
                result.trace = result.trace | {"retrieval": "aquery_data", "keys": sorted(data.keys())}
            else:
                answer = bridge.run_sync(bridge.query_answer(rag, req.query, mode=req.mode, top_k=req.top_k))
                result.answer = answer
                result.sources = []
            result.context = "\n\n".join(h.content for h in result.hits) or None
        except Exception as e:  # noqa: BLE001 — 检索失败是可观测结果，不向上抛断整个对照
            result.warnings.append(f"lightrag query failed: {type(e).__name__}: {e}")
        result.latency_ms = int((time.perf_counter() - t0) * 1000)
        return result


def get_registry(db: Session | None = None) -> RetrieverRegistry:
    reg = RetrieverRegistry()
    if db is not None:
        reg.register(NativeRetriever(db))
    reg.register(LightRAGRetriever(db))
    # AnythingLLM（开源知识库引擎）：无配置时也注册，retrieve 时如实 unavailable
    from app.rag.anythingllm import AnythingLLMRetriever

    reg.register(AnythingLLMRetriever())
    return reg


def retrieve(db: Session, req: RetrievalRequest) -> RetrievalResult:
    """统一入口：按 req.provider 路由。API / Evaluation Target / Agent 工具都用这里。"""
    provider = get_registry(db).get(req.provider)
    return provider.retrieve(req)


def compare_across(
    db: Session,
    query: str,
    *,
    plans: list[dict[str, Any]] | None = None,
    top_k: int = 5,
    index_name: str = "default",
) -> dict[str, Any]:
    """多方案并排对照（RAG Playground 与实验 A 的基础）。

    plans：[{"provider": "native", "mode": "bm25"}, ...]；
    默认跑 native 三模式 + lightrag 五模式，全部 only_context（纯检索对照）。
    """
    if plans is None:
        plans = [{"provider": "native", "mode": m} for m in ("bm25", "vector", "hybrid")] + [
            {"provider": "lightrag", "mode": m} for m in ("naive", "local", "global", "hybrid", "mix")
        ]
    results: dict[str, RetrievalResult] = {}
    for plan in plans:
        req = RetrievalRequest(
            query=query,
            provider=plan.get("provider", "native"),
            mode=plan.get("mode", "hybrid"),
            top_k=plan.get("top_k", top_k),
            index_name=plan.get("index_name", index_name),
            only_context=True,
            rerank=plan.get("rerank", False),
        )
        key = f"{req.provider}:{req.mode}"
        results[key] = retrieve(db, req)
    return {
        "query": query,
        "results": {k: v.to_dict() for k, v in results.items()},
        "native_overlap": _native_overlap(results),
    }


def _native_overlap(results: dict[str, RetrievalResult]) -> dict[str, int]:
    """native 三模式的 chunk_id 交集（与原 /compare 语义一致）。"""

    def ids(mode: str) -> set[int]:
        r = results.get(f"native:{mode}")
        return {h.chunk_id for h in r.hits if h.chunk_id is not None} if r else set()

    hb, hv, hh = ids("bm25"), ids("vector"), ids("hybrid")
    return {
        "hybrid_and_bm25": len(hh & hb),
        "hybrid_and_vector": len(hh & hv),
        "bm25_and_vector": len(hb & hv),
    }
