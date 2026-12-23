"""知识资产入库流程：保存 → 解析 → 切分 → 分类打标。"""

import logging
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.documents.chunker import chunk_document
from app.documents.classify import classify_document
from app.documents.parser import detect_type, parse_file
from app.llm.gateway import LLMGateway
from app.models import Document, DocumentChunk

logger = logging.getLogger(__name__)


def _save_upload(data: bytes, filename: str) -> tuple[str, str]:
    ext = Path(filename).suffix.lower()
    stored = f"{uuid.uuid4().hex}{ext}"
    path = get_settings().upload_dir / stored
    path.write_bytes(data)
    return stored, str(path)


def list_documents(db: Session, status: str | None = None, category: str | None = None) -> list[Document]:
    stmt = select(Document).order_by(Document.created_at.desc())
    if status:
        stmt = stmt.where(Document.status == status)
    if category:
        stmt = stmt.where(Document.category == category)
    return list(db.scalars(stmt))


def get_document(db: Session, doc_id: int) -> Document | None:
    return db.get(Document, doc_id)


def delete_document(db: Session, doc: Document) -> None:
    Path(doc.storage_path).unlink(missing_ok=True)
    db.delete(doc)
    db.commit()


def ingest(db: Session, gateway: LLMGateway, data: bytes, filename: str) -> Document:
    file_type = detect_type(filename)
    stored, path = _save_upload(data, filename)
    doc = Document(filename=filename, file_type=file_type, file_size=len(data), storage_path=path, status="uploaded")
    db.add(doc)
    db.commit()

    try:
        parsed = parse_file(Path(path), file_type)
    except Exception as e:  # 任何解析失败都落到 failed，避免半成品状态
        logger.exception("parse failed: %s", filename)
        return _fail(db, doc, f"parse failed: {e}")

    doc.text = parsed.text
    doc.char_count = parsed.char_count
    doc.page_count = parsed.page_count
    doc.status = "parsed"
    db.commit()

    chunks = chunk_document(parsed)
    for c in chunks:
        db.add(
            DocumentChunk(
                document_id=doc.id,
                seq=c.seq,
                content=c.content,
                char_count=c.char_count,
                page_start=c.page_start,
                page_end=c.page_end,
            )
        )
    doc.status = "chunked"
    db.commit()

    # 分类打标是增强步骤：没有模型密钥时保持 chunked，不影响后续流程
    meta = classify_document(gateway, db, parsed.text)
    if meta:
        doc.title = meta["title"] or doc.filename
        doc.category = meta["category"]
        doc.tags = ",".join(meta["tags"])
        doc.status = "indexed"
    db.commit()
    return doc


def _fail(db: Session, doc: Document, message: str) -> Document:
    doc.status = "failed"
    doc.error = message[:2000]
    db.commit()
    return doc


def to_dict(doc: Document, with_chunks: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": doc.id,
        "filename": doc.filename,
        "file_type": doc.file_type,
        "file_size": doc.file_size,
        "title": doc.title,
        "status": doc.status,
        "page_count": doc.page_count,
        "char_count": doc.char_count,
        "category": doc.category,
        "tags": [t for t in doc.tags.split(",") if t],
        "chunk_count": len(doc.chunks),
        "error": doc.error,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
        "updated_at": doc.updated_at.isoformat() if doc.updated_at else None,
    }
    if with_chunks:
        d["chunks"] = [
            {"seq": c.seq, "content": c.content, "page_start": c.page_start, "page_end": c.page_end}
            for c in sorted(doc.chunks, key=lambda c: c.seq)
        ]
    return d
