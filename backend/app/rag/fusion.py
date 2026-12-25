"""RRF 融合（Reciprocal Rank Fusion）与 Citation 组装。

RRF(d) = Σ_i 1 / (k + rank_i(d))，k 通常 60。
优点：不需要归一化各路分数（BM25 分数和余弦分数不可比），只看排名。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def rrf_fuse(
    ranked_lists: list[list[tuple[str, float]]],
    *,
    k: int = 60,
    top_k: int = 10,
    weights: list[float] | None = None,
) -> list[tuple[str, float]]:
    """多路召回结果融合。weights 与 ranked_lists 一一对应，默认全 1。"""
    if weights is None:
        weights = [1.0] * len(ranked_lists)
    if len(weights) != len(ranked_lists):
        raise ValueError("weights length must match ranked_lists")
    scores: dict[str, float] = {}
    for w, lst in zip(weights, ranked_lists, strict=True):
        for rank, (doc_id, _s) in enumerate(lst, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + w / (k + rank)
    fused = sorted(scores.items(), key=lambda x: (-x[1], x[0]))
    return fused[:top_k]


@dataclass
class Hit:
    """单条检索结果 + 溯源信息。"""

    chunk_id: int
    document_id: int
    filename: str
    content: str
    score: float
    page_start: int | None = None
    page_end: int | None = None
    doc_title: str | None = None
    category: str | None = None
    sources: list[str] = field(default_factory=list)  # 哪几路召回了它：bm25 / vector
    rank_scores: dict[str, float] = field(default_factory=dict)  # 各路原始分
    parent_content: str | None = None  # 父子分块：拼上下文用 parent 而非 child

    def citation(self) -> dict[str, Any]:
        """答案引用用：最小必要的溯源信息。"""
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "filename": self.filename,
            "page": [self.page_start, self.page_end] if self.page_start else None,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "filename": self.filename,
            "doc_title": self.doc_title,
            "category": self.category,
            "content": self.content,
            "score": round(self.score, 4),
            "page_start": self.page_start,
            "page_end": self.page_end,
            "sources": self.sources,
            "rank_scores": {k: round(v, 4) for k, v in self.rank_scores.items()},
            "has_parent": self.parent_content is not None,
        }


def build_context(hits: list[Hit], *, max_chars: int = 4000) -> tuple[str, list[dict[str, Any]]]:
    """把命中拼成给模型的上下文块，带编号引用。返回 (context_text, citations)。

    格式：
        [1] (filename p.3) 内容……
        [2] (filename) 内容……
    """
    parts: list[str] = []
    citations: list[dict[str, Any]] = []
    used = 0
    for i, h in enumerate(hits, start=1):
        # 父子分块：引用标注 child 命中，正文给 parent（完整上下文）
        body = h.parent_content or h.content
        block = f"[{i}] ({h.filename}{f' p.{h.page_start}' if h.page_start else ''}) {body}"
        if used + len(block) > max_chars and parts:
            break
        parts.append(block)
        used += len(block)
        c = h.citation()
        c["ref"] = i
        citations.append(c)
    return "\n\n".join(parts), citations
