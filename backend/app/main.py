import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import agent, capability, documents, evaluation, llm, ontology, rag, risk, system, wiki
from app.core.config import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        # 释放 LightRAG 实例存储与专用事件循环（M2.2.3 生命周期管理）
        from app.rag import lightrag_bridge

        lightrag_bridge.close_sync()

    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(system.router)
    app.include_router(llm.router)
    app.include_router(documents.router)
    app.include_router(ontology.router)
    app.include_router(agent.router)
    app.include_router(rag.router)
    app.include_router(evaluation.router)
    app.include_router(risk.router)
    app.include_router(capability.router)
    app.include_router(wiki.router)
    return app


app = create_app()
