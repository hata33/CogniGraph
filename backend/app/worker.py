"""Celery Worker：重负载任务（索引重建、批量评估）异步化。

代码就绪、按需启用：
- 需要 Redis：CG_CELERY_BROKER（默认 redis://localhost:6379/0）
- 启动：cd backend && celery -A app.worker worker --loglevel=info
- 未安装 celery / 无 Redis 时 import 不失败（延迟导入），API 层 fallback 到同步执行

任务体与同步实现共享同一套 service 函数（同一引擎，不同入口）——保证异步与同步结果一致。
测试直接调用任务函数体（不经过 broker），覆盖业务逻辑；broker 链路留给集成环境。
"""

from __future__ import annotations

import os
from typing import Any

try:
    from celery import Celery

    _CELERY_AVAILABLE = True
except ImportError:  # pragma: no cover
    _CELERY_AVAILABLE = False

BROKER = os.environ.get("CG_CELERY_BROKER", "redis://localhost:6379/0")

if _CELERY_AVAILABLE:
    app = Celery("cognigraph", broker=BROKER, backend=BROKER)
    app.conf.update(task_serializer="json", result_serializer="json", accept_content=["json"], timezone="Asia/Shanghai")
else:
    app = None


def _session():
    from app.core.db import SessionLocal

    return SessionLocal()


if _CELERY_AVAILABLE:

    @app.task(name="rag.rebuild_index")
    def rebuild_index(force: bool = False) -> dict[str, Any]:
        """全量重建 RAG 索引。大文档集耗时，是异步化的首要目标。"""
        from app.rag.indexer import Indexer

        db = _session()
        try:
            return Indexer(db).build(force=force)
        finally:
            db.close()

    @app.task(name="eval.run_experiment")
    def run_experiment(dataset_id: str, config: dict[str, Any], label: str = "") -> dict[str, Any]:
        """批量评估异步执行：数据集大 / agent 目标慢，都值得后台跑。"""
        from app.evaluation import service as svc
        from app.evaluation.schemas import ExperimentConfig

        db = _session()
        try:
            return svc.run_and_save(db, dataset_id, ExperimentConfig.from_dict(config), label=label)
        finally:
            db.close()

    @app.task(name="ontology.extract")
    def ontology_extract(document_id: int, ontology_id: int | None = None) -> dict[str, Any]:
        """AI 抽取异步执行（LLM 响应慢）。"""
        from app.api.routes.llm import get_gateway
        from app.ontology.extractor import extract_from_document

        db = _session()
        try:
            return extract_from_document(db, get_gateway(), document_id, ontology_id=ontology_id).to_dict()
        finally:
            db.close()

else:

    def _not_available(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("celery 未安装或 CG_CELERY_BROKER 未配置；当前为同步执行模式")

    rebuild_index = _not_available
    run_experiment = _not_available
    ontology_extract = _not_available
