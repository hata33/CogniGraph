from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.llm.gateway import LLMError, LLMGateway
from app.llm.registry import RegistryError, get_registry
from app.llm.router import NoModelAvailable
from app.models import LLMRequestLog

router = APIRouter(prefix="/api/llm", tags=["llm"])


class ChatRequest(BaseModel):
    messages: list[dict[str, str]] = Field(min_length=1)
    task: str = "chat"
    model: str | None = None
    temperature: float = Field(0.2, ge=0, le=2)
    max_tokens: int | None = Field(None, ge=1)
    json_mode: bool = False


def get_gateway() -> LLMGateway:
    return LLMGateway(get_registry())


@router.get("/models")
def list_models(gateway: LLMGateway = Depends(get_gateway)):
    return {"models": gateway.available_models()}


@router.get("/route")
def route_preview(task: str = "chat", model: str | None = None, gateway: LLMGateway = Depends(get_gateway)):
    """只展示降级链，不真正调用模型。"""
    try:
        return {"task": task, "requested": model, "chain": gateway.route_preview(task, model)}
    except RegistryError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/chat")
def chat(req: ChatRequest, db: Session = Depends(get_db), gateway: LLMGateway = Depends(get_gateway)):
    try:
        result = gateway.chat(
            req.messages,
            task=req.task,
            model=req.model,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            json_mode=req.json_mode,
            db=db,
        )
    except RegistryError as e:
        raise HTTPException(400, str(e)) from e
    except NoModelAvailable as e:
        raise HTTPException(503, str(e)) from e
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return {
        "content": result.content,
        "model": result.model,
        "provider": result.provider,
        "prompt_tokens": result.prompt_tokens,
        "completion_tokens": result.completion_tokens,
        "latency_ms": result.latency_ms,
        "attempts": result.attempts,
    }


@router.get("/logs")
def logs(limit: int = 50, db: Session = Depends(get_db)):
    stmt = select(LLMRequestLog).order_by(LLMRequestLog.id.desc()).limit(min(limit, 500))
    rows = db.scalars(stmt).all()
    return {"logs": [_log_dict(r) for r in rows]}


def _log_dict(r: LLMRequestLog) -> dict:
    return {
        "id": r.id,
        "task": r.task,
        "requested_model": r.requested_model,
        "served_model": r.served_model,
        "status": r.status,
        "prompt_tokens": r.prompt_tokens,
        "completion_tokens": r.completion_tokens,
        "latency_ms": r.latency_ms,
        "error": r.error,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }
