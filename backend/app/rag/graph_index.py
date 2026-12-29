"""LightRAG 图谱索引生命周期管理（V0.8 M2.3 / M2.4）。

职责：
1. 索引状态表 graph_indexes：pending → building → ready / failed，构建耗时、
   embedding 模型与维度快照、错误信息、代数（generation，重建时 +1）；
2. 文档映射表 graph_index_documents：Document ↔ LightRAG doc id 的可追踪关系，
   幂等写入（已 built 的文档跳过，failed 的重试）；
3. 构建编排：把已解析文档送进 LightRAG 管道。同步入口 run_in_executor 包裹，
   FastAPI BackgroundTasks / 后台线程调用（项目规模内足够；引入 Celery 时接口不变）。

诚实语义：
- 不宣称 exactly-once：构建在"已执行未落盘"窗口崩溃后重试可能重复抽取
  （LightRAG 按 doc id 幂等 ainsert，内容不变时其内部去重生效）；
- 多进程部署限制：JsonKV/NanoVectorDB/NetworkX 是本地文件存储，单进程独占；
  多 uvicorn worker 会写坏工作目录——部署文档已注明（deploy/compose.yaml 单 worker）。
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base
from app.rag.lightrag_bridge import _check_index_name, get_lightrag, run_sync

# 索引策略：仅自研 RAG / 仅图谱 / 双索引
INDEX_MODES = ("native", "lightrag", "dual")


class GraphIndex(Base):
    """LightRAG 索引实例的元信息与状态。一个 index_name 一行。"""

    __tablename__ = "graph_indexes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    # pending（已登记未构建）/ building / ready / failed
    generation: Mapped[int] = mapped_column(Integer, default=1)  # 重建 +1，旧代数据目录隔离
    embedder: Mapped[str | None] = mapped_column(String(128))  # 构建时的 embedder 名（Hashing/API）
    embedding_dim: Mapped[int | None] = mapped_column(Integer)  # 构建时维度（变更检测）
    doc_count: Mapped[int] = mapped_column(Integer, default=0)  # 成功写入的文档数
    error: Mapped[str | None] = mapped_column(Text)
    build_started_at: Mapped[datetime | None] = mapped_column(DateTime)
    build_finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    build_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class GraphIndexDocument(Base):
    """原始 Document 与 LightRAG 文档的可追踪映射。幂等写入依据。"""

    __tablename__ = "graph_index_documents"
    __table_args__ = (UniqueConstraint("index_name", "document_id", name="uq_graph_doc"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    index_name: Mapped[str] = mapped_column(String(64), index=True)
    document_id: Mapped[int] = mapped_column(Integer, index=True)
    lightrag_doc_id: Mapped[str] = mapped_column(String(128))  # 送入 ainsert 的稳定 id
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending / built / failed
    error: Mapped[str | None] = mapped_column(Text)
    built_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


# ---------- 状态操作 ----------


def ensure_graph_index(db: Session, name: str, *, create: bool = True) -> GraphIndex | None:
    """取（或建）索引行。index_name 白名单校验防路径越界。"""
    _check_index_name(name)
    row = db.query(GraphIndex).filter(GraphIndex.name == name).first()
    if row is None and create:
        row = GraphIndex(name=name, status="pending")
        db.add(row)
        db.commit()
    return row


def attach_documents(db: Session, name: str, document_ids: list[int]) -> list[GraphIndexDocument]:
    """登记待构建文档。已存在且 built 的保留（幂等）；pending/failed 的保留待重试。

    注意 Session 是 autoflush=False：同一批重复 id 先在内存去重，
    已存在的行用 filter_by 找不到未 flush 的同批新增，全靠内存判断。
    """
    _check_index_name(name)
    rows: list[GraphIndexDocument] = []
    seen: set[int] = set()
    for did in document_ids:
        if did in seen:
            continue
        seen.add(did)
        row = db.query(GraphIndexDocument).filter_by(index_name=name, document_id=did).first()
        if row is None:
            row = GraphIndexDocument(
                index_name=name,
                document_id=did,
                # 稳定幂等键：跨进程重启不变，LightRAG 按 id 去重
                lightrag_doc_id=f"doc-{did}",
                status="pending",
            )
            db.add(row)
        rows.append(row)
    db.commit()
    return rows


def mark_embedding_mismatch(db: Session, name: str) -> bool:
    """embedding 模型/维度与构建时不一致 → 标记需重建（generation 不变，前端提示重建）。"""
    from app.rag.vector import default_embedder

    row = ensure_graph_index(db, name)
    if row is None or row.status != "ready":
        return False
    embedder = default_embedder()
    dim = getattr(embedder, "dim", None)
    if row.embedding_dim and dim and int(dim) != int(row.embedding_dim):
        row.error = f"embedding dimension changed: built={row.embedding_dim}, current={dim}. rebuild required."
        db.commit()
        return True
    return False


# ---------- 构建 ----------


def build_graph_index(db: Session, name: str, *, force: bool = False) -> dict[str, Any]:
    """把 pending / failed 文档送进 LightRAG 管道。force=True 时重建：代数 +1，全部重跑。

    失败策略：单个文档失败不中断其余文档；构建结束后若存在失败文档且无成功文档 →
    索引 failed；部分成功 → ready 但 error 记录失败数（前端可重试失败项）。
    """
    _check_index_name(name)
    row = ensure_graph_index(db, name)
    assert row is not None
    if force:
        row.generation += 1
        db.query(GraphIndexDocument).filter_by(index_name=name).update({"status": "pending", "error": None})
        db.commit()

    if row.status == "building":
        return {"index": name, "status": "building", "skipped": "already building"}

    pending = (
        db.query(GraphIndexDocument)
        .filter_by(index_name=name)
        .filter(GraphIndexDocument.status.in_(["pending", "failed"]))
        .all()
    )
    if not pending:
        row.status = "ready" if row.doc_count > 0 else "pending"
        db.commit()
        return {"index": name, "status": row.status, "built": 0, "failed": 0, "message": "no pending documents"}

    from app.models import Document

    row.status = "building"
    row.build_started_at = datetime.now(UTC)
    row.error = None
    db.commit()

    from app.rag.vector import default_embedder

    embedder = default_embedder()
    row.embedder = type(embedder).__name__
    row.embedding_dim = getattr(embedder, "dim", None)
    db.commit()

    t0 = time.perf_counter()
    built = failed = 0
    errors: list[str] = []
    for gd in pending:
        doc = db.get(Document, gd.document_id)
        if doc is None or not (doc.text or "").strip():
            gd.status = "failed"
            gd.error = f"document {gd.document_id} missing or empty text"
            failed += 1
            db.commit()
            continue
        try:
            rag = get_lightrag(name)
            run_sync(
                _ingest_one(rag, gd.lightrag_doc_id, doc.text, retry_failed=gd.status == "failed"),
                timeout=600,
            )
            gd.status = "built"
            gd.error = None
            gd.built_at = datetime.now(UTC)
            built += 1
        except Exception as e:  # noqa: BLE001 — 单文档失败记录后继续
            gd.status = "failed"
            gd.error = f"{type(e).__name__}: {e}"
            failed += 1
            errors.append(gd.error)
            # 失败后丢弃缓存的 LightRAG 实例：重试时以当前 Gateway 重建
            # （实例可能绑定在构建期损坏的模型配置上）
            from app.rag.lightrag_bridge import drop_instance

            drop_instance(name)
        db.commit()

    row.build_ms = int((time.perf_counter() - t0) * 1000)
    row.build_finished_at = datetime.now(UTC)
    row.doc_count = built
    if built == 0 and failed > 0:
        row.status = "failed"
        row.error = f"{failed} documents failed; first error: {errors[0] if errors else 'unknown'}"
    else:
        row.status = "ready"
        if failed:
            row.error = f"{failed} documents failed (retry available)"
    db.commit()
    return {"index": name, "status": row.status, "built": built, "failed": failed, "build_ms": row.build_ms}


async def _ingest_one(rag, lightrag_doc_id: str, text: str, *, retry_failed: bool = False) -> None:
    """单文档写入（真实 LightRAG 管道：切片 → 实体/关系抽取 → 三路索引）。

    重试语义：1.5.9 对已存在 doc 的重复插入只记 duplicate 不重处理——
    失败重试必须先 adelete_by_doc_id 清掉原记录（连带清 LLM 缓存），再重建。
    """
    from app.rag import lightrag_bridge as bridge

    if retry_failed:
        # 存储必须先初始化（删除依赖 doc_status 已挂载）
        await bridge._ensure_ready(rag)
        try:
            await rag.adelete_by_doc_id(lightrag_doc_id, delete_llm_cache=True)
        except Exception:  # noqa: BLE001 — doc 不存在等情况：直接走插入
            pass
    await bridge.ingest(rag, text, doc_id=lightrag_doc_id)


def index_status(db: Session, name: str | None = None) -> list[dict[str, Any]]:
    """索引状态列表（Knowledge Hub / Playground 展示）。"""
    q = db.query(GraphIndex).order_by(GraphIndex.name)
    if name:
        q = q.filter(GraphIndex.name == name)
    rows = q.all()
    out = []
    for r in rows:
        doc_stats = dict(
            db.query(GraphIndexDocument.status, func.count(GraphIndexDocument.id))
            .filter_by(index_name=r.name)
            .group_by(GraphIndexDocument.status)
            .all()
        )
        out.append(
            {
                "name": r.name,
                "status": r.status,
                "generation": r.generation,
                "embedder": r.embedder,
                "embedding_dim": r.embedding_dim,
                "doc_count": r.doc_count,
                "documents": {k: int(v) for k, v in doc_stats.items()},
                "error": r.error,
                "build_ms": r.build_ms,
                "build_started_at": r.build_started_at.isoformat() if r.build_started_at else None,
                "build_finished_at": r.build_finished_at.isoformat() if r.build_finished_at else None,
            }
        )
    return out
