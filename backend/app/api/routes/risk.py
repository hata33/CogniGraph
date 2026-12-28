"""Risk Review API：季度风险清单与担保传导说明（PRD BR-02 / BR-03）。

只读。风险认定与处置须经季度评审人工确认——这里不提供任何写操作。
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.db import get_db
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


@router.get("/review/{version_id}")
def review(version_id: int, db: Session = Depends(get_db)):
    """季度风险清单：分级、触发条件、关键数值、条款依据、担保敞口与待补件项。"""
    try:
        return svc_review.build_review(db, version_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/exposure")
def exposure(body: ExposureIn, db: Session = Depends(get_db)):
    """担保传导说明：从某企业出发的传导路径，区分直接与间接影响。"""
    try:
        return svc_review.build_exposure_report(db, body.version_id, body.instance_id)
    except OntologyError as e:
        raise _err(e) from e
