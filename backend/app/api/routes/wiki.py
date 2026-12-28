"""Wiki API：LLM Wiki 的三个操作（SKILL.md 契约）。

- POST /api/wiki/ingest：来源 URL/文本 → raw/ + LLM 编译（无密钥时 pending）
- POST /api/wiki/query：检索 wiki + LLM 合成带引用回答（无密钥时降级返回片段）
- POST /api/wiki/lint：vendor 机械校验 grounding（纯离线）
- GET  /api/wiki/articles：浏览文章清单
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.wiki import service as svc
from app.wiki.store import WikiError, WikiNotInitialized, WikiStore

router = APIRouter(prefix="/api/wiki", tags=["wiki"])


def _store(db: Session | None = None) -> WikiStore:
    """wiki 根目录：data/wiki（与索引等运行时数据同层，不入 Git）。"""
    root = get_settings().data_dir / "wiki"
    return WikiStore(root)


def _err(e: Exception, status: int = 400) -> HTTPException:
    return HTTPException(status, str(e))


class IngestIn(BaseModel):
    topic: str = Field(min_length=1, max_length=61)
    slug: str = Field(min_length=1, max_length=61)
    content: str = Field(min_length=1)  # 来源文本（URL 抓取由前端/调用方先行完成）
    source_url: str = "manual"
    published: str | None = None


class QueryIn(BaseModel):
    question: str = Field(min_length=1)
    top_n: int = Field(5, ge=1, le=20)


@router.post("/ingest")
def ingest(body: IngestIn):
    store = _store()
    try:
        return svc.ingest(
            store,
            topic=body.topic,
            slug=body.slug,
            content=body.content,
            source_url=body.source_url,
            published=body.published,
        )
    except WikiError as e:
        raise _err(e) from e


@router.post("/query")
def query(body: QueryIn):
    store = _store()
    try:
        return svc.query(store, body.question, top_n=body.top_n)
    except WikiNotInitialized as e:
        raise _err(e, 409) from e


@router.post("/lint")
def lint():
    store = _store()
    try:
        return svc.lint(store)
    except WikiNotInitialized as e:
        raise _err(e, 409) from e


@router.get("/articles")
def articles():
    store = _store()
    if not store.is_initialized():
        return {"initialized": False, "articles": []}
    return {
        "initialized": True,
        "articles": [
            {
                "path": p.relative_to(store.root).as_posix(),
                "title": p.stem.replace("-", " "),
            }
            for p in store.list_articles()
        ],
    }
