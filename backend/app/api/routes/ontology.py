"""本体 API。所有写操作只对 draft 版本开放（service 层保证）。"""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.routes.llm import get_gateway
from app.core.db import get_db
from app.llm.gateway import LLMError, LLMGateway
from app.llm.router import NoModelAvailable
from app.ontology import extractor as svc_extract
from app.ontology import propagation as svc_propagation
from app.ontology import service as svc
from app.ontology.service import OntologyError

router = APIRouter(prefix="/api/ontology", tags=["ontology"])


def _err(e: OntologyError) -> HTTPException:
    return HTTPException(e.status, {"message": str(e), **(e.detail or {})})


# ---------- Pydantic 入参（宽松：允许任意 JSON 字段透传给 service） ----------


class OntologyIn(BaseModel):
    name: str
    slug: str
    description: str | None = None
    domain: str | None = None
    created_by: str | None = None


class VersionIn(BaseModel):
    from_version_id: int | None = None
    notes: str | None = None
    created_by: str | None = None


class PublishIn(BaseModel):
    published_by: str | None = None


class ConceptIn(BaseModel):
    slug: str | None = None
    name: str | None = None
    kind: str | None = None
    description: str | None = None
    parent_id: int | None = None
    color: str | None = None
    evidence_id: int | None = None


class AttributeIn(BaseModel):
    slug: str
    name: str
    description: str | None = None
    datatype: str = "string"
    unit: str | None = None
    required: bool = False
    enum_values: list | None = None
    min_value: float | None = None
    max_value: float | None = None
    evidence_id: int | None = None


class TermIn(BaseModel):
    term: str
    kind: str = "alias"
    scope_note: str | None = None
    evidence_id: int | None = None


class RelationIn(BaseModel):
    slug: str | None = None
    name: str | None = None
    kind: str | None = None
    description: str | None = None
    domain_id: int | None = None
    range_id: int | None = None
    min_cardinality: int | None = None
    max_cardinality: int | None = None
    confidence: float | None = None
    evidence_id: int | None = None


class ConstraintIn(BaseModel):
    slug: str
    name: str
    description: str | None = None
    type: str
    concept_id: int | None = None
    spec: dict = Field(default_factory=dict)
    severity: str = "error"
    enabled: bool = True
    evidence_id: int | None = None


class RuleIn(BaseModel):
    slug: str | None = None
    code: str | None = None
    name: str | None = None
    kind: str | None = None
    description: str | None = None
    when: dict | None = None
    then: dict | None = None
    scope: dict | None = None
    priority: int | None = None
    enabled: bool | None = None
    evidence_id: int | None = None


class CapabilityIn(BaseModel):
    slug: str | None = None
    name: str | None = None
    description: str | None = None
    inputs: list | None = None
    outputs: list | None = None
    steps: list | None = None
    depends_on_rules: list | None = None
    depends_on_concepts: list | None = None
    evidence_id: int | None = None


class InstanceIn(BaseModel):
    concept_id: int | None = None
    external_id: str | None = None
    name: str | None = None
    attributes: dict | None = None
    valid_from: str | None = None
    valid_to: str | None = None
    evidence_id: int | None = None


class InstanceRelationIn(BaseModel):
    relation_id: int
    source_id: int
    target_id: int
    kind: str = "observed"
    confidence: float | None = None
    evidence_id: int | None = None


class EvidenceIn(BaseModel):
    version_id: int | None = None
    document_id: int | None = None
    chunk_id: int | None = None
    page_number: int | None = None
    source_text: str
    extraction_method: str = "manual"
    confidence: float | None = None


class ReviewIn(BaseModel):
    status: str
    reviewed_by: str | None = None


class PropagateIn(BaseModel):
    version_id: int
    instance_id: int
    max_depth: int = Field(4, ge=1, le=8)
    include_kinds: list[str] | None = None


class ExtractIn(BaseModel):
    document_id: int
    ontology_id: int | None = None
    created_by: str | None = "extractor"


class FactsIn(BaseModel):
    facts: dict = Field(default_factory=dict)
    codes: list[str] | None = None


@router.post("/propagate")
def propagate(body: PropagateIn, db: Session = Depends(get_db)):
    """风险传导分析：沿传导假设做路径扩展，每节点应用规则引擎，产出带置信度的传导链。"""
    try:
        report = svc_propagation.propagate(
            db,
            body.version_id,
            body.instance_id,
            max_depth=body.max_depth,
            include_kinds=tuple(body.include_kinds) if body.include_kinds else ("causal_hypothesis", "dependency"),
        )
    except OntologyError as e:
        raise _err(e) from e
    return report.to_dict()


@router.post("/extract", status_code=201)
def extract(body: ExtractIn, db: Session = Depends(get_db), gateway: LLMGateway = Depends(get_gateway)):
    """AI 自动建模：文档 → draft 候选（概念/关系/规则/术语）+ Evidence。无模型密钥返回 503。"""
    try:
        report = svc_extract.extract_from_document(
            db, gateway, body.document_id, ontology_id=body.ontology_id, created_by=body.created_by
        )
    except OntologyError as e:
        raise _err(e) from e
    except NoModelAvailable as e:
        raise HTTPException(503, str(e)) from e
    except LLMError as e:
        raise HTTPException(502, str(e)) from e
    return report.to_dict()


# ---------- 本体与版本 ----------


@router.get("/ontologies")
def list_ontologies(db: Session = Depends(get_db)):
    return {"ontologies": [svc.ontology_to_dict(o, db=db) for o in svc.list_ontologies(db)]}


@router.post("/ontologies", status_code=201)
def create_ontology(body: OntologyIn, db: Session = Depends(get_db)):
    try:
        o = svc.create_ontology(db, **body.model_dump())
    except OntologyError as e:
        raise _err(e) from e
    return svc.ontology_to_dict(o, db=db)


@router.get("/ontologies/{ontology_id}")
def get_ontology(ontology_id: int, db: Session = Depends(get_db)):
    o = svc.get_ontology(db, ontology_id)
    if not o:
        raise HTTPException(404, "ontology not found")
    return svc.ontology_to_dict(o, db=db)


@router.get("/ontologies/{ontology_id}/versions")
def list_versions(ontology_id: int, db: Session = Depends(get_db)):
    o = svc.get_ontology(db, ontology_id)
    if not o:
        raise HTTPException(404, "ontology not found")
    vs = (
        db.query(svc.OntologyVersion)
        .filter(svc.OntologyVersion.ontology_id == ontology_id)
        .order_by(svc.OntologyVersion.id)
        .all()
    )
    return {"versions": [svc.version_to_dict(v, db=db) for v in vs]}


@router.post("/ontologies/{ontology_id}/versions", status_code=201)
def derive_version(ontology_id: int, body: VersionIn, db: Session = Depends(get_db)):
    try:
        v = svc.derive_version(db, ontology_id, **body.model_dump())
    except OntologyError as e:
        raise _err(e) from e
    return svc.version_to_dict(v, db=db)


@router.get("/versions/{version_id}")
def get_version(version_id: int, full: bool = False, db: Session = Depends(get_db)):
    v = svc.get_version(db, version_id)
    if not v:
        raise HTTPException(404, "version not found")
    return svc.version_to_dict(v, db=db, full=full)


@router.post("/versions/{version_id}/publish")
def publish_version(version_id: int, body: PublishIn, db: Session = Depends(get_db)):
    try:
        v, validation = svc.publish_version(db, version_id, published_by=body.published_by)
    except OntologyError as e:
        raise _err(e) from e
    return svc.version_to_dict(v, db=db) | {"validation": validation}


@router.get("/versions/{version_id}/diff/{other_id}")
def diff_versions(version_id: int, other_id: int, db: Session = Depends(get_db)):
    try:
        return svc.diff_versions(db, version_id, other_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/versions/{version_id}/validate")
def validate(version_id: int, db: Session = Depends(get_db)):
    try:
        return svc.run_validation(db, version_id)
    except OntologyError as e:
        raise _err(e) from e


# ---------- 概念 ----------


@router.post("/versions/{version_id}/concepts", status_code=201)
def create_concept(version_id: int, body: ConceptIn, db: Session = Depends(get_db)):
    data = body.model_dump(exclude_unset=True)
    try:
        c = svc.create_concept(db, version_id, data)
    except OntologyError as e:
        raise _err(e) from e
    return svc.concept_to_dict(c)


@router.patch("/versions/{version_id}/concepts/{concept_id}")
def update_concept(version_id: int, concept_id: int, body: ConceptIn, db: Session = Depends(get_db)):
    try:
        c = svc.update_concept(db, version_id, concept_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.concept_to_dict(c)


@router.delete("/versions/{version_id}/concepts/{concept_id}", status_code=204)
def delete_concept(version_id: int, concept_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_concept(db, version_id, concept_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/versions/{version_id}/concepts/{concept_id}/attributes", status_code=201)
def add_attribute(version_id: int, concept_id: int, body: AttributeIn, db: Session = Depends(get_db)):
    try:
        svc.add_attribute(db, version_id, concept_id, body.model_dump())
        c = db.get(svc.Concept, concept_id)
    except OntologyError as e:
        raise _err(e) from e
    return svc.concept_to_dict(c)


@router.delete("/versions/{version_id}/attributes/{attribute_id}", status_code=204)
def remove_attribute(version_id: int, attribute_id: int, db: Session = Depends(get_db)):
    try:
        svc.remove_attribute(db, version_id, attribute_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/versions/{version_id}/concepts/{concept_id}/terms", status_code=201)
def add_term(version_id: int, concept_id: int, body: TermIn, db: Session = Depends(get_db)):
    try:
        svc.add_term(db, version_id, concept_id, body.model_dump())
        c = db.get(svc.Concept, concept_id)
    except OntologyError as e:
        raise _err(e) from e
    return svc.concept_to_dict(c)


# ---------- 关系 ----------


@router.post("/versions/{version_id}/relations", status_code=201)
def create_relation(version_id: int, body: RelationIn, db: Session = Depends(get_db)):
    try:
        r = svc.create_relation(db, version_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.relation_to_dict(r)


@router.patch("/versions/{version_id}/relations/{relation_id}")
def update_relation(version_id: int, relation_id: int, body: RelationIn, db: Session = Depends(get_db)):
    try:
        r = svc.update_relation(db, version_id, relation_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.relation_to_dict(r)


@router.delete("/versions/{version_id}/relations/{relation_id}", status_code=204)
def delete_relation(version_id: int, relation_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_relation(db, version_id, relation_id)
    except OntologyError as e:
        raise _err(e) from e


# ---------- 约束 ----------


@router.post("/versions/{version_id}/constraints", status_code=201)
def create_constraint(version_id: int, body: ConstraintIn, db: Session = Depends(get_db)):
    try:
        c = svc.create_constraint(db, version_id, body.model_dump())
    except OntologyError as e:
        raise _err(e) from e
    return {"id": c.id, "slug": c.slug, "name": c.name, "type": c.type, "concept_id": c.concept_id, "spec": c.spec}


@router.delete("/versions/{version_id}/constraints/{constraint_id}", status_code=204)
def delete_constraint(version_id: int, constraint_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_constraint(db, version_id, constraint_id)
    except OntologyError as e:
        raise _err(e) from e


# ---------- 规则 ----------


@router.post("/versions/{version_id}/rules", status_code=201)
def create_rule(version_id: int, body: RuleIn, db: Session = Depends(get_db)):
    try:
        r = svc.create_rule(db, version_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.rule_to_dict(r)


@router.patch("/versions/{version_id}/rules/{rule_id}")
def update_rule(version_id: int, rule_id: int, body: RuleIn, db: Session = Depends(get_db)):
    try:
        r = svc.update_rule(db, version_id, rule_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.rule_to_dict(r)


@router.delete("/versions/{version_id}/rules/{rule_id}", status_code=204)
def delete_rule(version_id: int, rule_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_rule(db, version_id, rule_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/versions/{version_id}/rules/apply")
def apply_rules(version_id: int, body: FactsIn, db: Session = Depends(get_db)):
    try:
        hits = svc.apply_rules_for_version(db, version_id, body.facts, codes=body.codes)
    except OntologyError as e:
        raise _err(e) from e
    return {"hits": [h.to_dict() for h in hits], "count": len(hits)}


@router.post("/rules/{rule_id}/evaluate")
def evaluate_rule(rule_id: int, body: FactsIn, db: Session = Depends(get_db)):
    try:
        return svc.evaluate_rule(db, rule_id, body.facts)
    except OntologyError as e:
        raise _err(e) from e


# ---------- 能力 ----------


@router.post("/versions/{version_id}/capabilities", status_code=201)
def create_capability(version_id: int, body: CapabilityIn, db: Session = Depends(get_db)):
    try:
        c = svc.create_capability(db, version_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.capability_to_dict(c)


@router.patch("/versions/{version_id}/capabilities/{capability_id}")
def update_capability(version_id: int, capability_id: int, body: CapabilityIn, db: Session = Depends(get_db)):
    try:
        c = svc.update_capability(db, version_id, capability_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.capability_to_dict(c)


@router.delete("/versions/{version_id}/capabilities/{capability_id}", status_code=204)
def delete_capability(version_id: int, capability_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_capability(db, version_id, capability_id)
    except OntologyError as e:
        raise _err(e) from e


# ---------- 实例 ----------


@router.post("/versions/{version_id}/instances", status_code=201)
def create_instance(version_id: int, body: InstanceIn, db: Session = Depends(get_db)):
    try:
        i = svc.create_instance(db, version_id, body.model_dump())
    except OntologyError as e:
        raise _err(e) from e
    return svc.instance_to_dict(i, with_validation=True, db=db)


@router.get("/versions/{version_id}/instances")
def list_instances(version_id: int, concept: str | None = Query(None), db: Session = Depends(get_db)):
    try:
        items = svc.list_instances(db, version_id, concept, with_validation=True)
    except OntologyError as e:
        raise _err(e) from e
    return {"instances": [svc.instance_to_dict(i, with_validation=True, db=db) for i in items]}


@router.patch("/versions/{version_id}/instances/{instance_id}")
def update_instance(version_id: int, instance_id: int, body: InstanceIn, db: Session = Depends(get_db)):
    try:
        i = svc.update_instance(db, version_id, instance_id, body.model_dump(exclude_unset=True))
    except OntologyError as e:
        raise _err(e) from e
    return svc.instance_to_dict(i, with_validation=True, db=db)


@router.delete("/versions/{version_id}/instances/{instance_id}", status_code=204)
def delete_instance(version_id: int, instance_id: int, db: Session = Depends(get_db)):
    try:
        svc.delete_instance(db, version_id, instance_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/versions/{version_id}/instances/{instance_id}/validate")
def validate_instance(version_id: int, instance_id: int, db: Session = Depends(get_db)):
    try:
        return svc.run_instance_validation(db, version_id, instance_id)
    except OntologyError as e:
        raise _err(e) from e


@router.post("/versions/{version_id}/instance-relations", status_code=201)
def create_instance_relation(version_id: int, body: InstanceRelationIn, db: Session = Depends(get_db)):
    try:
        ir = svc.create_instance_relation(db, version_id, body.model_dump())
    except OntologyError as e:
        raise _err(e) from e
    return {
        "id": ir.id,
        "relation_id": ir.relation_id,
        "source_id": ir.source_id,
        "target_id": ir.target_id,
        "kind": ir.kind,
    }


@router.get("/versions/{version_id}/instance-relations")
def list_instance_relations(version_id: int, instance_id: int | None = Query(None), db: Session = Depends(get_db)):
    items = svc.list_instance_relations(db, version_id, instance_id)
    return {
        "relations": [
            {
                "id": r.id,
                "relation_id": r.relation_id,
                "source_id": r.source_id,
                "target_id": r.target_id,
                "kind": r.kind,
                "confidence": r.confidence,
            }
            for r in items
        ]
    }


# ---------- 证据 ----------


@router.post("/evidence", status_code=201)
def create_evidence(body: EvidenceIn, db: Session = Depends(get_db)):
    ev = svc.create_evidence(db, body.model_dump())
    return {"id": ev.id, "review_status": ev.review_status}


@router.get("/evidence")
def list_evidence(version_id: int | None = None, status: str | None = None, db: Session = Depends(get_db)):
    items = svc.list_evidence(db, version_id=version_id, status=status)
    return {"evidence": [svc._evidence(e) for e in items]}


@router.post("/evidence/{evidence_id}/review")
def review_evidence(evidence_id: int, body: ReviewIn, db: Session = Depends(get_db)):
    try:
        ev = svc.review_evidence(db, evidence_id, status=body.status, reviewed_by=body.reviewed_by)
    except OntologyError as e:
        raise _err(e) from e
    return svc._evidence(ev)
