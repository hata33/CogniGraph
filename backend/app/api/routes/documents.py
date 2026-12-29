from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.routes.llm import get_gateway
from app.core.db import get_db
from app.documents.parser import UnsupportedFileType
from app.documents.service import delete_document, get_document, ingest, list_documents, to_dict
from app.llm.gateway import LLMGateway
from app.rag.graph_index import INDEX_MODES, attach_documents

router = APIRouter(prefix="/api/documents", tags=["documents"])

MAX_UPLOAD_BYTES = 50 * 1024 * 1024


def _kickoff_graph_build(db: Session, doc_id: int, index_mode: str, index_name: str, tasks: BackgroundTasks) -> None:
    """按 index_mode 登记图谱索引文档并调度后台构建。

    上传请求不同步等待图谱抽取（LLM 逐 chunk 调用可能数十秒）；
    后台任务持有独立 Session，不占用请求作用域。
    """
    if index_mode not in ("lightrag", "dual"):
        return
    attach_documents(db, index_name, [doc_id])

    def _build_in_background() -> None:
        from app.core.db import SessionLocal
        from app.rag.graph_index import build_graph_index

        session = SessionLocal()
        try:
            build_graph_index(session, index_name)
        finally:
            session.close()

    tasks.add_task(_build_in_background)


@router.get("")
def list_all(status: str | None = None, category: str | None = None, db: Session = Depends(get_db)):
    return {"documents": [to_dict(d) for d in list_documents(db, status, category)]}


@router.post("", status_code=201)
async def upload(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    chunk_strategy: str = Form("window"),
    index_mode: str = Form("native"),
    index_name: str = Form("default"),
    db: Session = Depends(get_db),
    gateway: LLMGateway = Depends(get_gateway),
):
    if index_mode not in INDEX_MODES:
        raise HTTPException(422, f"index_mode must be one of {sorted(INDEX_MODES)}")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "file too large (max 50MB)")
    try:
        doc = ingest(db, gateway, data, file.filename or "unnamed", chunk_strategy=chunk_strategy)
    except UnsupportedFileType as e:
        raise HTTPException(415, str(e)) from e
    _kickoff_graph_build(db, doc.id, index_mode, index_name, background_tasks)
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
    index_mode: str = "native"
    index_name: str = "default"


@router.post("/text", status_code=201)
async def upload_text(
    body: TextIn,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    gateway: LLMGateway = Depends(get_gateway),
):
    """直接粘贴 Markdown / 纯文本入库。index_mode=lightrag/dual 时后台构建图谱索引。"""
    if body.index_mode not in INDEX_MODES:
        raise HTTPException(422, f"index_mode must be one of {sorted(INDEX_MODES)}")
    filename = body.filename if "." in body.filename else f"{body.filename}.md"
    try:
        doc = ingest(db, gateway, body.content.encode("utf-8"), filename, chunk_strategy=body.chunk_strategy)
    except UnsupportedFileType as e:
        raise HTTPException(415, str(e)) from e
    _kickoff_graph_build(db, doc.id, body.index_mode, body.index_name, background_tasks)
    return to_dict(doc)
