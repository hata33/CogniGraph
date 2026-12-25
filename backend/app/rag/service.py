"""RAG 对外服务：建索引、检索、注册为 Agent 工具。

Agent 工具 `search_knowledge` 是 RAG → Agent 的连接点。返回带引用的上下文文本，
Context Engine（V0.5）会把这段放进 Evidence 段并做排序。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.agent.tools import Tool, tool
from app.rag.fusion import build_context
from app.rag.indexer import Indexer
from app.rag.retriever import RetrievalConfig, phrase_boost_reranker


def get_indexer(db: Session, name: str = "default") -> Indexer:
    return Indexer(db, name=name)


def ensure_index(db: Session, name: str = "default", *, force: bool = False) -> dict[str, Any]:
    idx = get_indexer(db, name)
    return idx.build(force=force)


def search(
    db: Session,
    query: str,
    *,
    mode: str = "hybrid",
    top_k: int = 5,
    category: str | None = None,
    document_id: int | None = None,
    rerank: bool | str = True,  # True=确定性 / "api"=接口重排（无密钥退回确定性）/ False=关闭
    rewrite: bool = False,  # LLM 多查询改写（无密钥自动单查询）
    index_name: str = "default",
    with_context: bool = True,
) -> dict[str, Any]:
    idx = get_indexer(db, index_name)
    stats = idx.load()
    if not stats:
        stats = idx.build()
    if rerank == "api":
        from app.rag.rewrite_rerank import APIReranker

        reranker = APIReranker()
    else:
        reranker = phrase_boost_reranker if rerank else None
    rewriter = None
    if rewrite:
        from app.rag.rewrite_rerank import auto_query_rewriter

        rewriter = auto_query_rewriter()
    cfg = RetrievalConfig(
        mode=mode,
        top_k=top_k,
        category=category,
        document_id=document_id,
        reranker=reranker,
        query_rewriter=rewriter,
    )
    hits, trace = idx.retriever().search(query, cfg, with_trace=True)
    out: dict[str, Any] = {
        "query": query,
        "hits": [h.to_dict() for h in hits],
        "trace": trace.to_dict(),
        "index": stats,
    }
    if with_context:
        ctx, citations = build_context(hits)
        out["context"] = ctx
        out["citations"] = citations
    return out


# ---------- Agent 工具 ----------


def make_rag_tools(db: Session, index_name: str = "default") -> list[Tool]:
    @tool(
        name="search_knowledge",
        description="在知识库里检索与问题相关的文档片段，返回带编号引用的上下文。回答涉及企业制度、报告、业务规则时先调用它。",
        tags=["rag", "knowledge"],
    )
    def search_knowledge(query: str, top_k: int = 5, category: str | None = None) -> dict[str, Any]:
        """检索知识库。

        :param query: 检索问题或关键词，自然语言即可
        :param top_k: 返回片段数，默认 5
        :param category: 可选，限定文档分类
        """
        r = search(db, query, top_k=min(top_k, 10), category=category, index_name=index_name)
        return {
            "context": r["context"],
            "citations": r["citations"],
            "hit_count": len(r["hits"]),
            "sources": sorted({s for h in r["hits"] for s in h["sources"]}),
        }

    @tool(name="list_knowledge", description="列出知识库里已索引的文档及其片段数。", tags=["rag", "knowledge"])
    def list_knowledge() -> dict[str, Any]:
        idx = get_indexer(db, index_name)
        idx.load()
        docs: dict[int, dict[str, Any]] = {}
        for m in idx.meta.values():
            d = docs.setdefault(
                m.document_id,
                {"document_id": m.document_id, "filename": m.filename, "chunks": 0, "category": m.category},
            )
            d["chunks"] += 1
        return {"indexed_documents": len(docs), "documents": sorted(docs.values(), key=lambda d: d["document_id"])}

    return [search_knowledge, list_knowledge]
