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
    candidate_k: int | None = None,  # 融合前每路召回数（None=RetrievalConfig 默认 20）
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
        candidate_k=candidate_k or 20,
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

    return [search_knowledge, list_knowledge] + make_graph_tools(db, index_name)


# ---------- Agent 图谱工具（V0.8 M2.5） ----------


def make_graph_tools(db: Session, index_name: str = "default") -> list[Tool]:
    """LightRAG 图谱检索工具。

    Token 预算控制：search_graph 按 estimate_tokens 累积截断（chunks → entities →
    relations 顺序填充），避免把整张图谱塞进模型上下文；超预算的部分丢弃并在
    truncated 里如实报告。工具失败返回结构化 error（Runtime 视为工具结果，
    Agent 可降级换 search_knowledge）。
    """

    @tool(
        name="search_graph",
        description=(
            "在知识图谱中检索实体、关系和文档证据。适合多跳关系问题（股权链、担保链、"
            "企业间关联）和需要结构化证据的查询；普通事实查询请优先用 search_knowledge。"
        ),
        tags=["rag", "graph"],
    )
    def search_graph(
        query: str,
        top_k: int = 5,
        mode: str = "local",
        budget_tokens: int = 3000,
    ) -> dict[str, Any]:
        """图谱检索。

        :param query: 检索问题，自然语言
        :param top_k: 返回证据片段数上限
        :param mode: local=实体邻域 / global=主题 / hybrid=双路 / mix=全部 / naive=纯向量
        :param budget_tokens: 上下文 token 预算，超出部分截断
        """
        from app.agent.context import estimate_tokens
        from app.rag.lightrag_bridge import get_lightrag, run_sync
        from app.rag.lightrag_bridge import query_data as bridge_query_data

        try:
            rag = get_lightrag(index_name)
            data = run_sync(bridge_query_data(rag, query, mode=mode, top_k=min(top_k, 10)))
        except Exception as e:  # noqa: BLE001 — 工具失败是结果：返回结构化 error，Agent 可降级
            return {"error": f"graph search failed: {type(e).__name__}: {e}", "index": index_name, "mode": mode}

        # 预算填充：chunk 证据 → 实体 → 关系
        used = 0
        chunks_out: list[dict[str, Any]] = []
        entities_out: list[dict[str, Any]] = []
        relations_out: list[dict[str, Any]] = []
        truncated = {"chunks": 0, "entities": 0, "relations": 0}

        for c in data.get("chunks") or []:
            item = {"content": (c.get("content") or "")[:500], "source": c.get("file_path")}
            cost = estimate_tokens(item["content"])
            if used + cost > budget_tokens:
                truncated["chunks"] += 1
                continue
            used += cost
            chunks_out.append(item)

        for e in data.get("entities") or []:
            item = {
                "name": e.get("entity_name"),
                "type": e.get("entity_type"),
                "description": (e.get("description") or "")[:200],
                "source": e.get("file_path"),
            }
            cost = estimate_tokens(str(item))
            if used + cost > budget_tokens:
                truncated["entities"] += 1
                continue
            used += cost
            entities_out.append(item)

        for r in data.get("relationships") or []:
            item = {
                "source": r.get("src_id"),
                "target": r.get("tgt_id"),
                "keywords": r.get("keywords"),
                "description": (r.get("description") or "")[:200],
            }
            cost = estimate_tokens(str(item))
            if used + cost > budget_tokens:
                truncated["relations"] += 1
                continue
            used += cost
            relations_out.append(item)

        return {
            "query": query,
            "mode": mode,
            "chunks": chunks_out,
            "entities": entities_out,
            "relations": relations_out,
            "sources": sorted({c.get("file_path") for c in data.get("references") or [] if c.get("file_path")}),
            "token_estimate": used,
            "truncated": truncated,
        }

    @tool(
        name="list_graph_indexes",
        description="列出图谱索引及其构建状态、文档数、实体可查状态。",
        tags=["rag", "graph"],
    )
    def list_graph_indexes() -> dict[str, Any]:
        from app.rag.graph_index import index_status

        return {"indexes": index_status(db)}

    return [search_graph, list_graph_indexes]
