"""RAG API：索引管理、检索实验（三种模式对照）。"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.rag import service as svc
from app.rag.indexer import RagIndex

router = APIRouter(prefix="/api/rag", tags=["rag"])


class BuildRequest(BaseModel):
    force: bool = False
    index_name: str = "default"


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    mode: str = Field("hybrid", pattern="^(bm25|vector|hybrid)$")
    top_k: int = Field(5, ge=1, le=20)
    category: str | None = None
    document_id: int | None = None
    rerank: bool = True
    index_name: str = "default"


class CompareRequest(BaseModel):
    """同一查询跑三种模式，返回对照。Evaluation 的 EXP-002 / 003 原型。"""

    query: str
    top_k: int = Field(5, ge=1, le=20)
    category: str | None = None
    index_name: str = "default"


@router.post("/index/build")
def build(req: BuildRequest, db: Session = Depends(get_db)):
    return svc.ensure_index(db, req.index_name, force=req.force)


@router.get("/index")
def list_indexes(db: Session = Depends(get_db)):
    rows = db.query(RagIndex).order_by(RagIndex.name).all()
    return {
        "indexes": [
            {
                "name": r.name,
                "embedder": r.embedder,
                "chunk_count": r.chunk_count,
                "built_at": r.built_at.isoformat() if r.built_at else None,
                "build_ms": r.build_ms,
            }
            for r in rows
        ]
    }


@router.post("/search")
def search(req: SearchRequest, db: Session = Depends(get_db)):
    return svc.search(
        db,
        req.query,
        mode=req.mode,
        top_k=req.top_k,
        category=req.category,
        document_id=req.document_id,
        rerank=req.rerank,
        index_name=req.index_name,
    )


@router.post("/compare")
def compare(req: CompareRequest, db: Session = Depends(get_db)):
    """三种模式同查询对照。只跑检索，不拼 context。"""
    out: dict = {"query": req.query, "results": {}}
    for mode in ("bm25", "vector", "hybrid"):
        r = svc.search(
            db,
            req.query,
            mode=mode,
            top_k=req.top_k,
            category=req.category,
            index_name=req.index_name,
            rerank=False,
            with_context=False,
        )
        out["results"][mode] = {
            "hits": [{"chunk_id": h["chunk_id"], "score": h["score"], "filename": h["filename"]} for h in r["hits"]],
            "trace": r["trace"],
        }

    # 重叠度：hybrid 与 bm25 / vector 的 top-k 交集
    def ids(mode):
        return {h["chunk_id"] for h in out["results"][mode]["hits"]}

    hb, hv, hh = ids("bm25"), ids("vector"), ids("hybrid")
    out["overlap"] = {
        "hybrid∩bm25": len(hh & hb),
        "hybrid∩vector": len(hh & hv),
        "bm25∩vector": len(hb & hv),
        "only_vector_in_hybrid": len(hh & hv - hb),
        "only_bm25_in_hybrid": len(hh & hb - hv),
    }
    return out


# ---------- LightRAG（GraphRAG，源码集成） ----------


class LightRAGIngestRequest(BaseModel):
    text: str = Field(min_length=1)
    doc_id: str | None = None
    index_name: str = "default"


class LightRAGQueryRequest(BaseModel):
    query: str = Field(min_length=1)
    mode: str = Field("hybrid", pattern="^(naive|local|global|hybrid|mix)$")
    top_k: int = Field(6, ge=1, le=20)
    only_context: bool = False  # True=只取检索上下文（诊断用）
    index_name: str = "default"


@router.post("/lightrag/ingest")
async def lightrag_ingest(req: LightRAGIngestRequest):
    """写入文本并构建 LightRAG 图谱索引（同步等待完成）。"""
    from app.rag import lightrag_bridge as bridge

    rag = bridge.get_lightrag(req.index_name)
    return await bridge.run_on_worker(bridge.ingest(rag, req.text, doc_id=req.doc_id))


@router.post("/lightrag/query")
async def lightrag_query(req: LightRAGQueryRequest):
    """LightRAG 检索：naive=纯向量 / local=实体 / global=主题 / hybrid=关键词双路 / mix=全混合。"""
    from app.rag import lightrag_bridge as bridge

    rag = bridge.get_lightrag(req.index_name)
    return await bridge.run_on_worker(
        bridge.query(rag, req.query, mode=req.mode, top_k=req.top_k, only_context=req.only_context)
    )


# ---------- 图谱索引生命周期（V0.8 M2.3/M2.4） ----------


class GraphBuildRequest(BaseModel):
    document_ids: list[int] = Field(default_factory=list)  # 追加待构建文档（可空=只重试失败项）
    force: bool = False


@router.get("/graph/indexes")
def graph_index_list(db: Session = Depends(get_db)):
    from app.rag.graph_index import index_status

    return {"indexes": index_status(db)}


@router.post("/graph/indexes/{name}/build")
def graph_index_build(name: str, req: GraphBuildRequest, db: Session = Depends(get_db)):
    """手动构建/重建/失败重试。同步执行（管理操作；上传管线走后台任务）。"""
    from app.rag.graph_index import attach_documents, build_graph_index, ensure_graph_index

    try:
        ensure_graph_index(db, name)
        if req.document_ids:
            attach_documents(db, name, req.document_ids)
        return build_graph_index(db, name, force=req.force)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/graph/indexes/{name}/graph")
async def graph_data(
    name: str,
    label: str = "*",
    max_depth: int = 2,
    max_nodes: int = 300,
    db: Session = Depends(get_db),
):
    """读取 LightRAG 索引的图谱子网（节点/边）供前端可视化。

    label='*' 返回全图（受 LightRAG max_graph_nodes 上限约束）；
    其余值按实体名做局部展开（max_depth 跳数）。
    索引不存在 → 404；未 ready → 409。
    """
    from app.rag import lightrag_bridge as bridge
    from app.rag.graph_index import index_status

    statuses = {s["name"]: s for s in index_status(db, name)}
    if name not in statuses:
        raise HTTPException(404, f"graph index not found: {name}")
    if statuses[name].get("status") != "ready":
        raise HTTPException(409, f"graph index not ready: {statuses[name].get('status')}")

    rag = bridge.get_lightrag(name)
    kg = await bridge.run_on_worker(rag.get_knowledge_graph(label, max_depth=max_depth, max_nodes=max_nodes))
    return {
        "nodes": [
            {
                "id": n.id,
                "labels": n.labels,
                "entity_type": n.properties.get("entity_type"),
                "description": n.properties.get("description"),
                "degree": n.properties.get("degree"),
            }
            for n in kg.nodes
        ],
        "edges": [
            {
                "id": e.id,
                "source": e.source,
                "target": e.target,
                "description": e.properties.get("description"),
                "keywords": e.properties.get("keywords"),
                "weight": e.properties.get("weight"),
            }
            for e in kg.edges
        ],
        "is_truncated": kg.is_truncated,
    }


# ---------- 统一检索（V0.8 M2.2：Native / LightRAG 同一协议） ----------


class UnifiedSearchRequest(BaseModel):
    query: str = Field(min_length=1)
    provider: str = Field("native", pattern="^(native|lightrag)$")
    mode: str = Field("hybrid")  # native: bm25/vector/hybrid；lightrag: naive/local/global/hybrid/mix
    top_k: int = Field(5, ge=1, le=20)
    candidate_k: int | None = Field(None, ge=1, le=100)
    index_name: str = "default"
    category: str | None = None
    document_id: int | None = None
    rerank: bool | str = True
    rewrite: bool = False
    only_context: bool = False
    trace_enabled: bool = True


class UnifiedCompareRequest(BaseModel):
    """多方案并排对照（默认 native 三模式 + lightrag 五模式，全部纯检索）。"""

    query: str = Field(min_length=1)
    top_k: int = Field(5, ge=1, le=20)
    index_name: str = "default"
    plans: list[dict[str, str]] | None = None


@router.post("/unified/search")
def unified_search(req: UnifiedSearchRequest, db: Session = Depends(get_db)):
    from app.rag.unified import RetrievalRequest, retrieve

    result = retrieve(
        db,
        RetrievalRequest(
            query=req.query,
            provider=req.provider,
            mode=req.mode,
            top_k=req.top_k,
            candidate_k=req.candidate_k,
            index_name=req.index_name,
            category=req.category,
            document_id=req.document_id,
            rerank=req.rerank,
            rewrite=req.rewrite,
            only_context=req.only_context,
            trace_enabled=req.trace_enabled,
        ),
    )
    return result.to_dict()


@router.post("/unified/compare")
def unified_compare(req: UnifiedCompareRequest, db: Session = Depends(get_db)):
    from app.rag.unified import compare_across

    return compare_across(db, req.query, plans=req.plans, top_k=req.top_k, index_name=req.index_name)
