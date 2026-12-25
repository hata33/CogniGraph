"""索引器：DB chunk → BM25 + 向量索引，持久化到 rag_indexes 表。

为什么不用 FTS5 / pgvector 起步：
- 一个 Retriever 实例要在 SQLite 和 PG 上行为一致，便于测试与对照实验
- 几千 chunk 的内存索引 + JSON 持久化足够快；万级以上再换
- 索引可序列化 → 可以按 embedder 名缓存多个版本（hashing / api），Evaluation 对照用

增量：index_document / remove_document 后 save()。
注意：不改 documents.status——那个字段的 indexed 表示「LLM 分类完成」（阶段 1 语义），
RAG 索引状态以 rag_indexes.meta 里有哪些 chunk 为准，两个正交状态不混用。
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base
from app.models import Document, DocumentChunk
from app.rag.bm25 import BM25Index
from app.rag.retriever import ChunkMeta, Retriever
from app.rag.vector import Embedder, VectorIndex, default_embedder


class RagIndex(Base):
    """一份持久化索引。name = embedder 名（如 hashing-256），不同 embedder 不混用。"""

    __tablename__ = "rag_indexes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    embedder: Mapped[str] = mapped_column(String(64))
    bm25: Mapped[dict] = mapped_column(JSON)
    vectors: Mapped[dict] = mapped_column(JSON)
    meta: Mapped[dict] = mapped_column(JSON)  # key → ChunkMeta dict
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    built_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC))
    build_ms: Mapped[int] = mapped_column(Integer, default=0)


class Indexer:
    def __init__(self, db: Session, embedder: Embedder | None = None, name: str = "default") -> None:
        self.db = db
        self.embedder = embedder or default_embedder()
        self.name = name
        self.bm25 = BM25Index()
        self.vector = VectorIndex(embedder=self.embedder)
        self.meta: dict[str, ChunkMeta] = {}

    # ---------- 查询 chunk ----------

    def _iter_chunks(self, document_ids: list[int] | None = None):
        q = self.db.query(DocumentChunk).join(Document, DocumentChunk.document_id == Document.id)
        if document_ids:
            q = q.filter(DocumentChunk.document_id.in_(document_ids))
        # child 命中 → 用 parent 内容拼上下文（父子分块：检索精确，上下文完整）
        base = self.db.query(DocumentChunk).join(Document, DocumentChunk.document_id == Document.id)
        parents: dict[int, str] = {
            row.id: row.content
            for row in base.with_entities(DocumentChunk.id, DocumentChunk.content)
            .filter(DocumentChunk.chunk_kind == "parent")
            .all()
        }
        for c in (
            q.filter(DocumentChunk.chunk_kind.in_(("window", "semantic", "child")))
            .order_by(DocumentChunk.document_id, DocumentChunk.seq)
            .all()
        ):
            d = c.document
            yield ChunkMeta(
                id=c.id,
                document_id=c.document_id,
                filename=d.filename,
                content=c.content,
                page_start=c.page_start,
                page_end=c.page_end,
                doc_title=d.title,
                category=d.category,
                parent_content=parents.get(c.parent_id) if c.parent_id else None,
            )

    # ---------- 构建 / 增量 ----------

    def build(self, *, force: bool = False) -> dict[str, Any]:
        """全量重建。force=False 时若索引已存在且非空则加载。"""
        if not force:
            loaded = self.load()
            if loaded:
                return loaded
        self.bm25 = BM25Index()
        self.vector = VectorIndex(embedder=self.embedder)
        self.meta = {}
        t0 = time.perf_counter()
        metas = list(self._iter_chunks())
        if not metas:
            return self.save(build_ms=0)
        vecs = self.embedder.embed_batch([m.content for m in metas])
        for m, v in zip(metas, vecs, strict=True):
            key = str(m.id)
            self.bm25.add(key, m.content)
            self.vector.add_precomputed(key, v)
            self.meta[key] = m
        return self.save(build_ms=int((time.perf_counter() - t0) * 1000))

    def index_document(self, document_id: int) -> int:
        """单文档增量。返回新索引的 chunk 数。"""
        metas = list(self._iter_chunks([document_id]))
        if not metas:
            return 0
        for m in metas:
            self.remove_chunk(m.id)
        vecs = self.embedder.embed_batch([m.content for m in metas])
        for m, v in zip(metas, vecs, strict=True):
            key = str(m.id)
            self.bm25.add(key, m.content)
            self.vector.add_precomputed(key, v)
            self.meta[key] = m
        self.save()
        return len(metas)

    def remove_document(self, document_id: int) -> int:
        keys = [k for k, m in self.meta.items() if m.document_id == document_id]
        for k in keys:
            self.remove_chunk(int(k))
        if keys:
            self.save()
        return len(keys)

    def remove_chunk(self, chunk_id: int) -> None:
        key = str(chunk_id)
        self.bm25.remove(key)
        self.vector.remove(key)
        self.meta.pop(key, None)

    # ---------- 持久化 ----------

    def save(self, *, build_ms: int | None = None) -> dict[str, Any]:
        row = self.db.query(RagIndex).filter(RagIndex.name == self.name).first()
        payload = dict(
            embedder=self.embedder.name,
            bm25=self.bm25.to_dict(),
            vectors=self.vector.vectors,
            meta={k: m.__dict__ for k, m in self.meta.items()},
            chunk_count=len(self.meta),
            built_at=datetime.now(UTC),
        )
        if build_ms is not None:
            payload["build_ms"] = build_ms
        if row:
            for k, v in payload.items():
                setattr(row, k, v)
        else:
            row = RagIndex(name=self.name, **payload)
            self.db.add(row)
        self.db.commit()
        return self.stats()

    def load(self) -> dict[str, Any] | None:
        row = self.db.query(RagIndex).filter(RagIndex.name == self.name).first()
        if not row or not row.meta:
            return None
        if row.embedder != self.embedder.name:
            # embedder 换了（比如配了密钥），旧向量不可用，重建
            return None
        self.bm25 = BM25Index.from_dict(row.bm25)
        self.vector = VectorIndex(
            embedder=self.embedder, vectors={k: [float(x) for x in v] for k, v in row.vectors.items()}
        )
        self.meta = {k: ChunkMeta(**v) for k, v in row.meta.items()}
        return self.stats()

    def stats(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "embedder": self.embedder.name,
            "chunks": len(self.meta),
            "documents": len({m.document_id for m in self.meta.values()}),
        }

    def retriever(self) -> Retriever:
        return Retriever(bm25=self.bm25, vector=self.vector, meta=self.meta)
