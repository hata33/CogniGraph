"""Evaluation API：数据集、评估器目录、实验运行、对比、合成数据集。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.evaluation import service as svc
from app.evaluation.evaluators import available_evaluators
from app.evaluation.schemas import EvaluatorSpec, ExperimentConfig

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


def _err(e: svc.EvaluationError) -> HTTPException:
    return HTTPException(e.status, str(e))


class DatasetIn(BaseModel):
    name: str
    kind: str = "rag"
    description: str = ""
    tags: list[str] = []
    cases: list[dict] = Field(min_length=1)


class EvaluatorIn(BaseModel):
    type: str
    params: dict = Field(default_factory=dict)
    weight: float = 1.0


class ExperimentIn(BaseModel):
    dataset_id: str
    label: str = ""
    target_type: str = Field("rag", pattern="^(rag|rag_qa|agent|function|lightrag|unified)$")
    target_config: dict = Field(default_factory=dict)
    evaluators: list[EvaluatorIn] = Field(min_length=1)
    repeat: int = Field(1, ge=1, le=5)
    run_async: bool = False  # 需 Celery worker 运行中；否则同步
    provider: str = Field("native", pattern="^(native|deepeval)$")  # 评估引擎（实验 B 对照用）


class CompareIn(BaseModel):
    experiment_ids: list[str] = Field(min_length=2)
    labels: list[str] = []


class HumanReviewIn(BaseModel):
    case_id: str
    passed: bool
    by: str = "reviewer"
    note: str | None = None


class NewVersionIn(BaseModel):
    name: str | None = None
    cases: list[dict] | None = None


class SynthesizeIn(BaseModel):
    name: str = "synthetic-rag"
    n: int = Field(10, ge=1, le=50)


@router.get("/evaluators")
def evaluators():
    """评估器目录：前端 Lab 页的下拉数据源。"""
    return {"evaluators": available_evaluators()}


@router.get("/providers")
def providers():
    """评估框架目录：native（自研）/ deepeval（官方，装了可选依赖才出现）。"""
    from app.evaluation.providers import list_providers

    return {"providers": list_providers()}


@router.post("/datasets", status_code=201)
def create_dataset(body: DatasetIn, db: Session = Depends(get_db)):
    try:
        return svc.create_dataset(db, **body.model_dump())
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.get("/datasets")
def list_datasets(db: Session = Depends(get_db)):
    return {"datasets": svc.list_datasets(db)}


@router.get("/datasets/{dataset_id}")
def get_dataset(dataset_id: str, with_cases: bool = Query(True), db: Session = Depends(get_db)):
    try:
        return svc.get_dataset(db, dataset_id, with_cases=with_cases)
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.delete("/datasets/{dataset_id}", status_code=204)
def delete_dataset(dataset_id: str, db: Session = Depends(get_db)):
    try:
        svc.delete_dataset(db, dataset_id)
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.post("/datasets/{dataset_id}/versions", status_code=201)
def new_dataset_version(dataset_id: str, body: NewVersionIn, db: Session = Depends(get_db)):
    """派生新版本：cases 复制（可整体替换）。旧版本与其实验结果不受影响。"""
    try:
        return svc.new_dataset_version(
            db, dataset_id, name=body.name, case_mutations={"cases": body.cases} if body.cases else None
        )
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.get("/datasets/{dataset_id}/lineage")
def dataset_lineage(dataset_id: str, db: Session = Depends(get_db)):
    try:
        return svc.dataset_lineage(db, dataset_id)
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.post("/datasets/synthesize", status_code=201)
def synthesize(body: SynthesizeIn, db: Session = Depends(get_db)):
    try:
        return svc.synthesize_rag_dataset(db, name=body.name, n=body.n)
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.post("/experiments/run")
def run_experiment(body: ExperimentIn, db: Session = Depends(get_db)):
    if body.run_async:
        try:
            from app.worker import run_experiment as async_task

            task = async_task.delay(
                body.dataset_id,
                ExperimentConfig(
                    target_type=body.target_type,
                    target_config=body.target_config,
                    evaluators=[EvaluatorSpec(**e.model_dump()) for e in body.evaluators],
                    repeat=body.repeat,
                    provider=body.provider,
                ).to_dict(),
                body.label,
            )
            return {"task_id": task.id, "status": "queued"}
        except ImportError:
            pass  # celery 未安装 → 同步
    cfg = ExperimentConfig(
        target_type=body.target_type,
        target_config=body.target_config,
        evaluators=[EvaluatorSpec(**e.model_dump()) for e in body.evaluators],
        repeat=body.repeat,
        provider=body.provider,
    )
    try:
        return svc.run_and_save(db, body.dataset_id, cfg, label=body.label)
    except svc.EvaluationError as e:
        raise _err(e) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("/experiments")
def list_experiments(dataset_id: str | None = None, db: Session = Depends(get_db)):
    return {"experiments": svc.list_experiments(db, dataset_id)}


@router.post("/experiments/{experiment_id}/human-review")
def human_review(experiment_id: str, body: HumanReviewIn, db: Session = Depends(get_db)):
    """人工复核单个 case 的判定。机器 pass_rate 不动，human_pass_rate 单独算。"""
    try:
        return svc.submit_human_review(db, experiment_id, body.case_id, passed=body.passed, by=body.by, note=body.note)
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: str, db: Session = Depends(get_db)):
    try:
        return svc.get_experiment(db, experiment_id)
    except svc.EvaluationError as e:
        raise _err(e) from e


@router.post("/compare")
def compare(body: CompareIn, db: Session = Depends(get_db)):
    try:
        return svc.compare(db, body.experiment_ids, body.labels or None)
    except svc.EvaluationError as e:
        raise _err(e) from e
