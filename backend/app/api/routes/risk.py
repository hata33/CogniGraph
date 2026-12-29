"""Risk Review API：季度风险清单、担保传导说明、规则执行审计（PRD BR-02/03/06）。

风险认定与处置须经季度评审人工确认——除审计批次生成外不提供写操作；
审计批次是判定记录（事实），不是处置动作。
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.ontology import audit as svc_audit
from app.ontology.explain import explain_exposure
from app.ontology.service import OntologyError
from app.risk import review as svc_review

router = APIRouter(prefix="/api/risk", tags=["risk"])


def _err(e: OntologyError) -> HTTPException:
    return HTTPException(e.status, {"message": str(e), **(e.detail or {})})


class ReviewIn(BaseModel):
    version_id: int


class ExposureIn(BaseModel):
    version_id: int
    instance_id: int
    max_depth: int = Field(4, ge=1, le=8)


class AuditIn(BaseModel):
    version_id: int
    label: str | None = Field(None, max_length=64)  # 批次标签（如 2026Q3）
    data_version_id: int | None = None  # 规则版本×数据版本分离（derive 不拷贝实例）


@router.get("/review/{version_id}")
def review(version_id: int, db: Session = Depends(get_db)):
    """季度风险清单：分级、触发条件、关键数值、条款依据、担保敞口与待补件项。"""
    try:
        return svc_review.build_review(db, version_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/exposure")
def exposure(body: ExposureIn, db: Session = Depends(get_db)):
    """担保传导说明（结构报告）：从某企业出发的传导路径，区分直接与间接影响。"""
    try:
        return svc_review.build_exposure_report(db, body.version_id, body.instance_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/exposure/explain")
def exposure_explain(body: ExposureIn, db: Session = Depends(get_db)):
    """担保传导说明（业务语言）：直接担保人、间接影响链、金额与台账编号。"""
    try:
        return explain_exposure(
            db, body.version_id, body.instance_id, max_depth=body.max_depth
        )
    except OntologyError as e:
        raise _err(e) from e


@router.post("/audit")
def run_audit(body: AuditIn, db: Session = Depends(get_db)):
    """生成审计批次：版本全部实例 × 全部启用规则的判定记录（BR-06 跨季度地基）。"""
    try:
        return svc_audit.audit_version(
            db, body.version_id, label=body.label, data_version_id=body.data_version_id
        )
    except OntologyError as e:
        raise _err(e) from e


@router.get("/audit")
def query_audit(
    batch_id: str | None = Query(None),
    version_id: int | None = Query(None),
    db: Session = Depends(get_db),
):
    """查询审计记录：按批次或版本。四态 hit/not_hit/missing_data/error 如实返回。"""
    rows = svc_audit.list_evaluations(db, batch_id=batch_id, version_id=version_id)
    return {"n": len(rows), "evaluations": rows}

