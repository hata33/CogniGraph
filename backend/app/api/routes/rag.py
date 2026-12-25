"""RAG API：索引管理、检索实验（三种模式对照）。"""

from fastapi import APIRouter, Depends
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
