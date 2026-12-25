"""Retriever：多路召回 → RRF 融合 → Hit 列表。检索策略可配置。

Query Rewrite / Multi-Query / Reranker 是钩子：V0.3 留接口，不实现 LLM 改写（没密钥也能跑）。
非 LLM 的 rerank 钩子 V0.3 提供一个简单的"长度惩罚 + 精确短语加分"。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.rag.bm25 import BM25Index
from app.rag.fusion import Hit, rrf_fuse
from app.rag.vector import VectorIndex


@dataclass
class RetrievalConfig:
    mode: str = "hybrid"  # bm25 / vector / hybrid
    top_k: int = 5
    candidate_k: int = 20  # 每路召回数量（融合前）
    rrf_k: int = 60
    bm25_weight: float = 1.0
    vector_weight: float = 1.0
    # 可选钩子
    query_rewriter: Callable[[str], list[str]] | None = None  # Multi-Query：返回改写后的多个查询
    reranker: Callable[[str, list[Hit]], list[Hit]] | None = None
    # 元数据过滤：category / document_id
    category: str | None = None
    document_id: int | None = None


@dataclass
class ChunkMeta:
    """索引里每个 chunk 的元信息，命中后组装 Hit 用。"""

    id: int
    document_id: int
    filename: str
    content: str
    page_start: int | None = None
    page_end: int | None = None
    doc_title: str | None = None
    category: str | None = None
    parent_content: str | None = None  # 父子分块：child 命中 → parent 上下文

    def passes(self, cfg: RetrievalConfig) -> bool:
        if cfg.category and self.category != cfg.category:
            return False
        if cfg.document_id and self.document_id != cfg.document_id:
            return False
        return True


@dataclass
class RetrievalTrace:
    """一次检索的诊断信息。Evaluation 和 Inspector 用。"""

    query: str
    rewritten: list[str] = field(default_factory=list)
    mode: str = "hybrid"
    bm25_candidates: int = 0
    vector_candidates: int = 0
    fused: int = 0
    reranked: bool = False
    returned: int = 0

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class Retriever:
    bm25: BM25Index
    vector: VectorIndex
    meta: dict[str, ChunkMeta]  # chunk key → meta
    config: RetrievalConfig = field(default_factory=RetrievalConfig)

    def search(
        self, query: str, config: RetrievalConfig | None = None, *, with_trace: bool = False
    ) -> list[Hit] | tuple[list[Hit], RetrievalTrace]:
        cfg = config or self.config
        trace = RetrievalTrace(query=query, mode=cfg.mode)

        queries = [query]
        if cfg.query_rewriter:
            queries = [q for q in cfg.query_rewriter(query) if q] or [query]
        trace.rewritten = queries

        bm25_lists: list[list[tuple[str, float]]] = []
        vec_lists: list[list[tuple[str, float]]] = []
        for q in queries:
            if cfg.mode in ("bm25", "hybrid"):
                lst = [(k, s) for k, s in self.bm25.search(q, cfg.candidate_k) if self._passes(k, cfg)]
                bm25_lists.append(lst)
            if cfg.mode in ("vector", "hybrid"):
                lst = [(k, s) for k, s in self.vector.search(q, cfg.candidate_k) if self._passes(k, cfg)]
                vec_lists.append(lst)

        trace.bm25_candidates = len({k for lst in bm25_lists for k, _ in lst})
        trace.vector_candidates = len({k for lst in vec_lists for k, _ in lst})

        # 多查询：同一路的多个查询结果先各自融合（等权），再跨路融合（按权重）
        lists: list[list[tuple[str, float]]] = []
        weights: list[float] = []
        if bm25_lists:
            lists.append(rrf_fuse(bm25_lists, k=cfg.rrf_k, top_k=cfg.candidate_k))
            weights.append(cfg.bm25_weight)
        if vec_lists:
            lists.append(rrf_fuse(vec_lists, k=cfg.rrf_k, top_k=cfg.candidate_k))
            weights.append(cfg.vector_weight)
        if not lists:
            hits: list[Hit] = []
            return (hits, trace) if with_trace else hits

        fused = rrf_fuse(lists, k=cfg.rrf_k, top_k=cfg.candidate_k, weights=weights)
        trace.fused = len(fused)

        # 各路原始分，便于解释
        scores: dict[str, dict[str, float]] = {}
        for q in queries:
            for k, s in self.bm25.search(q, cfg.candidate_k):
                scores.setdefault(k, {})["bm25"] = max(scores.get(k, {}).get("bm25", 0.0), round(s, 4))
            for k, s in self.vector.search(q, cfg.candidate_k):
                scores.setdefault(k, {})["vector"] = max(scores.get(k, {}).get("vector", 0.0), round(s, 4))

        hits = []
        for key, score in fused:
            m = self.meta.get(key)
            if not m:
                continue
            sources = [s for s in ("bm25", "vector") if s in scores.get(key, {})]
            hits.append(
                Hit(
                    chunk_id=m.id,
                    document_id=m.document_id,
                    filename=m.filename,
                    content=m.content,
                    score=score,
                    page_start=m.page_start,
                    page_end=m.page_end,
                    doc_title=m.doc_title,
                    category=m.category,
                    sources=sources,
                    rank_scores=scores.get(key, {}),
                    parent_content=m.parent_content,
                )
            )
        if cfg.reranker:
            hits = cfg.reranker(query, hits)
            trace.reranked = True
        hits = hits[: cfg.top_k]
        trace.returned = len(hits)
        return (hits, trace) if with_trace else hits

    def _passes(self, key: str, cfg: RetrievalConfig) -> bool:
        m = self.meta.get(key)
        return bool(m and m.passes(cfg))


# ---------- 简单 reranker（非 LLM） ----------


def phrase_boost_reranker(query: str, hits: list[Hit], *, boost: float = 0.3, length_penalty: int = 600) -> list[Hit]:
    """精确短语出现加分；超长 chunk 轻微降权（信息密度低）。不改变 score 本身，只改顺序。"""
    q = query.strip()
    if not q:
        return hits

    def adj(h: Hit) -> float:
        s = h.score
        if q in h.content:
            s *= 1 + boost
        if len(h.content) > length_penalty:
            s *= 0.9
        return s

    return sorted(hits, key=lambda h: (-adj(h), h.chunk_id))
