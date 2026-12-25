from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.routes.llm import get_gateway
from app.core.db import get_db
from app.documents.parser import UnsupportedFileType
from app.documents.service import delete_document, get_document, ingest, list_documents, to_dict
from app.llm.gateway import LLMGateway

router = APIRouter(prefix="/api/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


@router.get("")
def list_all(status: str | None = None, category: str | None = None, db: Session = Depends(get_db)):
    return {"documents": [to_dict(d) for d in list_documents(db, status, category)]}


@router.post("", status_code=201)
async def upload(
    file: UploadFile = File(...),
    chunk_strategy: str = Form("window"),
    db: Session = Depends(get_db),
    gateway: LLMGateway = Depends(get_gateway),
):
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file too large (max 50MB)")
    try:
        doc = ingest(db, gateway, data, file.filename or "unnamed", chunk_strategy=chunk_strategy)
    except UnsupportedFileType as e:
        raise HTTPException(415, str(e)) from e
    return to_dict(doc)


@router.get("/{doc_id}")
def detail(doc_id: int, db: Session = Depends(get_db)):
    doc = get_document(db, doc_id)
    if not doc:
        raise HTTPException(404, "document not found")
    return to_dict(doc, with_chunks=True)


@router.delete("/{doc_id}", status_code=204)
def remove(doc_id: int, db: Session = Depends(get_db)):
    doc = get_document(db, doc_id)
    if not doc:
        raise HTTPException(404, "document not found")
    delete_document(db, doc)


class TextIn(BaseModel):
    filename: str
    content: str
    chunk_strategy: str = "window"


@router.post("/text", status_code=201)
async def upload_text(body: TextIn, db: Session = Depends(get_db), gateway: LLMGateway = Depends(get_gateway)):
    """直接粘贴 Markdown / 纯文本入库。"""
    filename = body.filename if "." in body.filename else f"{body.filename}.md"
    try:
        doc = ingest(db, gateway, body.content.encode("utf-8"), filename, chunk_strategy=body.chunk_strategy)
    except UnsupportedFileType as e:
        raise HTTPException(415, str(e)) from e
    return to_dict(doc)
