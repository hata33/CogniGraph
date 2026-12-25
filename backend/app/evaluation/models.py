"""评估系统的持久化：数据集与实验结果。结果整体存 JSON（含 case 级明细），便于回放与对比。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


def _utcnow():
    return datetime.now(UTC)


class EvaluationDataset(Base):
    __tablename__ = "evaluation_datasets"

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(16), default="rag")
    data: Mapped[dict] = mapped_column(JSON)  # Dataset.to_dict() 全量（含 cases）
    case_count: Mapped[int] = mapped_column(Integer, default=0)
    parent_dataset_id: Mapped[str | None] = mapped_column(String(32), index=True)  # 版本谱系
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)


class EvaluationExperiment(Base):
    __tablename__ = "evaluation_experiments"

    id: Mapped[int] = mapped_column(primary_key=True)
    experiment_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    dataset_id: Mapped[str] = mapped_column(String(32), index=True)
    label: Mapped[str] = mapped_column(String(128), default="")
    target_type: Mapped[str] = mapped_column(String(16))
    config: Mapped[dict] = mapped_column(JSON)  # ExperimentConfig.to_dict()
    result: Mapped[dict] = mapped_column(JSON)  # ExperimentResult.to_dict() 全量
    n_cases: Mapped[int] = mapped_column(Integer, default=0)
    pass_rate: Mapped[float] = mapped_column(default=0.0)
    mean_score: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow)
