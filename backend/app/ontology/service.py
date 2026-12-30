"""本体服务层：版本状态机、CRUD、发布、Diff、证据审核、规则应用。

写操作只允许在 draft 版本；published 只读。
"""

from datetime import datetime

from sqlalchemy.orm import Session

from app.ontology.models import (
    REVIEW_ACCEPTED,
    REVIEW_REJECTED,
    VERSION_ARCHIVED,
    VERSION_DRAFT,
    VERSION_PUBLISHED,
    Attribute,
    Capability,
    Concept,
    Constraint,
    Evidence,
    InstanceRelation,
    Ontology,
    OntologyInstance,
    OntologyVersion,
    Relation,
    Rule,
    SemanticTerm,
)
from app.ontology.rules import RuleHit, RuleSpec, apply_rules, evaluate_single
from app.ontology.validator import validate_instance, validate_version


class OntologyError(Exception):
    def __init__(self, message: str, *, status: int = 400, detail: dict | None = None):
        super().__init__(message)
        self.status = status
        self.detail = detail


# ---------- 序列化 ----------


def _evidence(ev: Evidence | None) -> dict | None:
    if not ev:
        return None
    return {
        "id": ev.id,
        "document_id": ev.document_id,
        "chunk_id": ev.chunk_id,
        "page_number": ev.page_number,
        "source_text": ev.source_text,
        "extraction_method": ev.extraction_method,
        "confidence": ev.confidence,
        "review_status": ev.review_status,
        "reviewed_by": ev.reviewed_by,
        "reviewed_at": ev.reviewed_at.isoformat() if ev.reviewed_at else None,
    }


def concept_to_dict(c: Concept, *, with_attrs: bool = True) -> dict:
    d = {
        "id": c.id,
        "slug": c.slug,
        "name": c.name,
        "kind": c.kind,
        "description": c.description,
        "parent_id": c.parent_id,
        "color": c.color,
        "evidence": _evidence(c.evidence),
    }
    if with_attrs:
        d["attributes"] = [
            {
                "id": a.id,
                "slug": a.slug,
                "name": a.name,
                "datatype": a.datatype,
                "unit": a.unit,
                "required": a.required,
                "enum_values": a.enum_values,
                "min_value": a.min_value,
                "max_value": a.max_value,
                "description": a.description,
            }
            for a in c.attributes
        ]
        d["terms"] = [{"id": t.id, "term": t.term, "kind": t.kind, "scope_note": t.scope_note} for t in c.terms]
    return d


def relation_to_dict(r: Relation) -> dict:
    return {
        "id": r.id,
        "slug": r.slug,
        "name": r.name,
        "kind": r.kind,
        "description": r.description,
        "domain_id": r.domain_id,
        "range_id": r.range_id,
        "min_cardinality": r.min_cardinality,
        "max_cardinality": r.max_cardinality,
        "confidence": r.confidence,
        "inverse_of_id": r.inverse_of_id,
    }


def rule_to_dict(r: Rule) -> dict:
    return {
        "id": r.id,
        "slug": r.slug,
        "code": r.code,
        "name": r.name,
        "kind": r.kind,
        "description": r.description,
        "when": r.when,
        "then": r.then,
        "scope": r.scope,
        "priority": r.priority,
        "enabled": r.enabled,
        "evidence": _evidence(r.evidence),
    }


def capability_to_dict(c: Capability) -> dict:
    return {
        "id": c.id,
        "slug": c.slug,
        "name": c.name,
        "description": c.description,
        "inputs": c.inputs,
        "outputs": c.outputs,
        "steps": c.steps,
        "depends_on_rules": c.depends_on_rules,
        "depends_on_concepts": c.depends_on_concepts,
    }


def instance_to_dict(i: OntologyInstance, *, with_validation: bool = False, db: Session | None = None) -> dict:
    d = {
        "id": i.id,
        "concept_id": i.concept_id,
        "concept_slug": i.concept.slug if i.concept else None,
        "external_id": i.external_id,
        "name": i.name,
        "attributes": i.attributes,
        "valid_from": i.valid_from.isoformat() if i.valid_from else None,
        "valid_to": i.valid_to.isoformat() if i.valid_to else None,
        "evidence": _evidence(i.evidence),
    }
    if with_validation and db is not None:
        d["validation"] = validate_instance(db, i).to_dict()
    return d


def version_to_dict(v: OntologyVersion, *, db: Session | None = None, full: bool = False) -> dict:
    d = {
        "id": v.id,
        "ontology_id": v.ontology_id,
        "version_label": v.version_label,
        "status": v.status,
        "parent_version_id": v.parent_version_id,
        "notes": v.notes,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "published_at": v.published_at.isoformat() if v.published_at else None,
        "published_by": v.published_by,
    }
    if db is not None:
        vid = v.id
        d["counts"] = {
            "concepts": db.query(Concept).filter(Concept.version_id == vid).count(),
            "relations": db.query(Relation).filter(Relation.version_id == vid).count(),
            "rules": db.query(Rule).filter(Rule.version_id == vid).count(),
            "capabilities": db.query(Capability).filter(Capability.version_id == vid).count(),
            "instances": db.query(OntologyInstance).filter(OntologyInstance.version_id == vid).count(),
        }
    if full and db is not None:
        d["concepts"] = [concept_to_dict(c) for c in db.query(Concept).filter(Concept.version_id == v.id).all()]
        d["relations"] = [relation_to_dict(r) for r in db.query(Relation).filter(Relation.version_id == v.id).all()]
        d["constraints"] = [
            {
                "id": c.id,
                "slug": c.slug,
                "name": c.name,
                "type": c.type,
                "concept_id": c.concept_id,
                "spec": c.spec,
                "severity": c.severity,
                "enabled": c.enabled,
            }
            for c in db.query(Constraint).filter(Constraint.version_id == v.id).all()
        ]
        d["rules"] = [rule_to_dict(r) for r in db.query(Rule).filter(Rule.version_id == v.id).all()]
        d["capabilities"] = [
            capability_to_dict(c) for c in db.query(Capability).filter(Capability.version_id == v.id).all()
        ]
        d["instances"] = [
            instance_to_dict(i) for i in db.query(OntologyInstance).filter(OntologyInstance.version_id == v.id).all()
        ]
    return d


def ontology_to_dict(o: Ontology, *, db: Session | None = None) -> dict:
    d = {
        "id": o.id,
        "name": o.name,
        "slug": o.slug,
        "description": o.description,
        "domain": o.domain,
    }
    if db is not None:
        published = (
            db.query(OntologyVersion)
            .filter(OntologyVersion.ontology_id == o.id, OntologyVersion.status == VERSION_PUBLISHED)
            .order_by(OntologyVersion.published_at.desc())
            .first()
        )
        draft = (
            db.query(OntologyVersion)
            .filter(OntologyVersion.ontology_id == o.id, OntologyVersion.status == VERSION_DRAFT)
            .first()
        )
        d["published_version_id"] = published.id if published else None
        d["published_label"] = published.version_label if published else None
        d["draft_version_id"] = draft.id if draft else None
        d["draft_label"] = draft.version_label if draft else None
    return d


# ---------- 本体与版本 ----------


def list_ontologies(db: Session) -> list[Ontology]:
    return db.query(Ontology).order_by(Ontology.id).all()


def get_ontology(db: Session, ontology_id: int) -> Ontology | None:
    return db.get(Ontology, ontology_id)


def create_ontology(
    db: Session, *, name: str, slug: str, description: str | None, domain: str | None, created_by: str | None
) -> Ontology:
    if db.query(Ontology).filter((Ontology.slug == slug) | (Ontology.name == name)).first():
        raise OntologyError(f"本体 name 或 slug 已存在：{name} / {slug}", status=409)
    o = Ontology(name=name, slug=slug, description=description, domain=domain)
    db.add(o)
    db.flush()
    db.add(OntologyVersion(ontology_id=o.id, version_label="0.1.0", status=VERSION_DRAFT, created_by=created_by))
    db.commit()
    return o


def get_version(db: Session, version_id: int) -> OntologyVersion | None:
    return db.get(OntologyVersion, version_id)


def _require_draft(db: Session, version_id: int) -> OntologyVersion:
    v = get_version(db, version_id)
    if not v:
        raise OntologyError("version not found", status=404)
    if v.status != VERSION_DRAFT:
        raise OntologyError(f"版本 {v.version_label} 已{v.status}，只读。请派生新 draft。", status=409)
    return v


def _next_label(current: str) -> str:
    parts = (current or "0.0.0").split(".")
    try:
        parts = [int(p) for p in parts[:3]] + [0] * (3 - len(parts[:3]))
    except ValueError:
        parts = [0, 0, 0]
    parts[2] += 1
    return ".".join(map(str, parts))


def derive_version(
    db: Session, ontology_id: int, *, from_version_id: int | None = None, notes: str | None, created_by: str | None
) -> OntologyVersion:
    """从某个版本（默认 published）派生新 draft，深拷贝全部元素。"""
    o = get_ontology(db, ontology_id)
    if not o:
        raise OntologyError("ontology not found", status=404)
    existing_draft = (
        db.query(OntologyVersion)
        .filter(OntologyVersion.ontology_id == ontology_id, OntologyVersion.status == VERSION_DRAFT)
        .first()
    )
    if existing_draft:
        raise OntologyError(f"已存在 draft 版本 {existing_draft.version_label}，请先发布或归档", status=409)

    if from_version_id:
        src = get_version(db, from_version_id)
        if not src or src.ontology_id != ontology_id:
            raise OntologyError("源版本不存在", status=404)
    else:
        src = (
            db.query(OntologyVersion)
            .filter(OntologyVersion.ontology_id == ontology_id, OntologyVersion.status == VERSION_PUBLISHED)
            .order_by(OntologyVersion.published_at.desc())
            .first()
        )
        if not src:
            raise OntologyError("没有可派生的 published 版本", status=409)

    label = _next_label(_max_label(db, ontology_id))
    dst = OntologyVersion(
        ontology_id=ontology_id,
        version_label=label,
        status=VERSION_DRAFT,
        parent_version_id=src.id,
        notes=notes,
        created_by=created_by,
    )
    db.add(dst)
    db.flush()
    _copy_elements(db, src.id, dst.id)
    db.commit()
    return dst


def _max_label(db: Session, ontology_id: int) -> str:
    labels = [
        v.version_label for v in db.query(OntologyVersion).filter(OntologyVersion.ontology_id == ontology_id).all()
    ]

    def key(s):
        try:
            return tuple(int(p) for p in s.split(".")[:3])
        except ValueError:
            return (0, 0, 0)

    return max(labels, key=key) if labels else "0.0.0"


def _copy_elements(db: Session, src_vid: int, dst_vid: int) -> None:
    """版本派生时的深拷贝。Evidence 不复制（证据属于来源，不属于版本）。"""
    id_map: dict[str, dict[int, int]] = {}

    def remember(kind, old_id, new_id):
        id_map.setdefault(kind, {})[old_id] = new_id

    for c in db.query(Concept).filter(Concept.version_id == src_vid).all():
        n = Concept(
            version_id=dst_vid,
            name=c.name,
            slug=c.slug,
            kind=c.kind,
            description=c.description,
            color=c.color,
            evidence_id=c.evidence_id,
        )
        db.add(n)
        db.flush()
        remember("concept", c.id, n.id)
    for c in db.query(Concept).filter(Concept.version_id == src_vid).all():
        if c.parent_id:
            db.get(Concept, id_map["concept"][c.id]).parent_id = id_map["concept"].get(c.parent_id)
    for a in db.query(Attribute).filter(Attribute.version_id == src_vid).all():
        n = Attribute(
            version_id=dst_vid,
            concept_id=id_map["concept"][a.concept_id],
            slug=a.slug,
            name=a.name,
            description=a.description,
            datatype=a.datatype,
            unit=a.unit,
            required=a.required,
            enum_values=a.enum_values,
            min_value=a.min_value,
            max_value=a.max_value,
            evidence_id=a.evidence_id,
        )
        db.add(n)
        remember("attribute", a.id, None)  # 不需要回查
    for t in db.query(SemanticTerm).filter(SemanticTerm.version_id == src_vid).all():
        db.add(
            SemanticTerm(
                version_id=dst_vid,
                concept_id=id_map["concept"][t.concept_id],
                term=t.term,
                kind=t.kind,
                scope_note=t.scope_note,
                evidence_id=t.evidence_id,
            )
        )
    for r in db.query(Relation).filter(Relation.version_id == src_vid).all():
        n = Relation(
            version_id=dst_vid,
            name=r.name,
            slug=r.slug,
            kind=r.kind,
            description=r.description,
            domain_id=id_map["concept"].get(r.domain_id),
            range_id=id_map["concept"].get(r.range_id),
            min_cardinality=r.min_cardinality,
            max_cardinality=r.max_cardinality,
            confidence=r.confidence,
            evidence_id=r.evidence_id,
        )
        db.add(n)
        db.flush()
        remember("relation", r.id, n.id)
    for r in db.query(Relation).filter(Relation.version_id == src_vid).all():
        if r.inverse_of_id:
            db.get(Relation, id_map["relation"][r.id]).inverse_of_id = id_map["relation"].get(r.inverse_of_id)
    for c in db.query(Constraint).filter(Constraint.version_id == src_vid).all():
        db.add(
            Constraint(
                version_id=dst_vid,
                name=c.name,
                slug=c.slug,
                description=c.description,
                type=c.type,
                concept_id=id_map["concept"].get(c.concept_id),
                spec=c.spec,
                severity=c.severity,
                enabled=c.enabled,
                evidence_id=c.evidence_id,
            )
        )
    for r in db.query(Rule).filter(Rule.version_id == src_vid).all():
        db.add(
            Rule(
                version_id=dst_vid,
                name=r.name,
                slug=r.slug,
                description=r.description,
                code=r.code,
                kind=r.kind,
                when=r.when,
                then=r.then,
                scope=r.scope,
                priority=r.priority,
                enabled=r.enabled,
                evidence_id=r.evidence_id,
            )
        )
    for c in db.query(Capability).filter(Capability.version_id == src_vid).all():
        db.add(
            Capability(
                version_id=dst_vid,
                name=c.name,
                slug=c.slug,
                description=c.description,
                inputs=c.inputs,
                outputs=c.outputs,
                steps=c.steps,
                depends_on_rules=c.depends_on_rules,
                depends_on_concepts=c.depends_on_concepts,
                evidence_id=c.evidence_id,
            )
        )


def publish_version(db: Session, version_id: int, *, published_by: str | None) -> tuple[OntologyVersion, dict]:
    """发布：结构校验必须通过；把旧的 published 归档。"""
    v = get_version(db, version_id)
    if not v:
        raise OntologyError("version not found", status=404)
    if v.status != VERSION_DRAFT:
        raise OntologyError("只有 draft 版本可以发布", status=409)
    result = validate_version(db, version_id)
    if not result.ok:
        raise OntologyError("结构校验未通过，不能发布", status=422, detail=result.to_dict())

    for old in (
        db.query(OntologyVersion)
        .filter(OntologyVersion.ontology_id == v.ontology_id, OntologyVersion.status == VERSION_PUBLISHED)
        .all()
    ):
        old.status = VERSION_ARCHIVED
    v.status = VERSION_PUBLISHED
    v.published_at = datetime.now()
    v.published_by = published_by
    db.commit()
    return v, result.to_dict()


def diff_versions(db: Session, a_id: int, b_id: int) -> dict:
    """两版本 Diff：按 slug 比较 concepts / relations / rules / capabilities / constraints。

    比较时把 domain/range/parent/concept 这类跨表 ID 换成 slug，否则派生版本（深拷贝后 ID 必然不同）会被误判为"已修改"。
    """
    a, b = get_version(db, a_id), get_version(db, b_id)
    if not a or not b:
        raise OntologyError("version not found", status=404)
    if a.ontology_id != b.ontology_id:
        raise OntologyError("只能比较同一本体的版本", status=400)

    def concept_slug_map(vid: int) -> dict[int, str]:
        return {c.id: c.slug for c in db.query(Concept).filter(Concept.version_id == vid).all()}

    def snapshot(vid: int, model, cols: dict):
        cmap = concept_slug_map(vid)
        out = {}
        for x in db.query(model).filter(model.version_id == vid).all():
            row = {}
            for k in cols:
                v = getattr(x, k)
                if k in ("domain_id", "range_id", "parent_id", "concept_id") and v is not None:
                    v = cmap.get(v, f"<deleted:{v}>")
                row[k] = v
            out[x.slug] = row
        return out

    out: dict = {"a": a.version_label, "b": b.version_label, "added": {}, "removed": {}, "changed": {}}
    specs = {
        "concepts": (Concept, {"name", "kind", "description", "parent_id"}),
        "relations": (Relation, {"name", "kind", "description", "domain_id", "range_id", "confidence"}),
        "constraints": (Constraint, {"name", "type", "spec", "severity", "enabled", "concept_id"}),
        "rules": (Rule, {"name", "when", "then", "scope", "priority", "enabled"}),
        "capabilities": (Capability, {"name", "inputs", "outputs", "steps", "depends_on_rules", "depends_on_concepts"}),
    }
    for key, (model, cols) in specs.items():
        sa, sb = snapshot(a.id, model, cols), snapshot(b.id, model, cols)
        out["added"][key] = sorted(set(sb) - set(sa))
        out["removed"][key] = sorted(set(sa) - set(sb))
        out["changed"][key] = {
            s: {k: {"a": sa[s][k], "b": sb[s][k]} for k in cols if sa[s][k] != sb[s][k]}
            for s in sorted(set(sa) & set(sb))
            if sa[s] != sb[s]
        }
    return out


# ---------- 元素 CRUD（泛型） ----------


def _unique(db: Session, model, version_id: int, slug: str, exclude_id: int | None = None) -> None:
    q = db.query(model).filter(model.version_id == version_id, model.slug == slug)
    if exclude_id:
        q = q.filter(model.id != exclude_id)
    if q.first():
        raise OntologyError(f"slug 已存在：{slug}", status=409)


def _get_concept(db: Session, version_id: int, concept_id: int | None) -> Concept | None:
    if concept_id is None:
        return None
    c = db.get(Concept, concept_id)
    if not c or c.version_id != version_id:
        raise OntologyError("concept 不存在于本版本", status=400)
    return c


def create_concept(db: Session, version_id: int, data: dict) -> Concept:
    v = _require_draft(db, version_id)
    _unique(db, Concept, v.id, data["slug"])
    parent = _get_concept(db, v.id, data.get("parent_id"))
    c = Concept(
        version_id=v.id,
        slug=data["slug"],
        name=data["name"],
        kind=data.get("kind", "entity"),
        description=data.get("description"),
        parent_id=parent.id if parent else None,
        color=data.get("color"),
        evidence_id=data.get("evidence_id"),
    )
    db.add(c)
    db.commit()
    return c


def update_concept(db: Session, version_id: int, concept_id: int, data: dict) -> Concept:
    v = _require_draft(db, version_id)
    c = _get_concept(db, v.id, concept_id)
    if not c:
        raise OntologyError("concept not found", status=404)
    if "slug" in data and data["slug"] != c.slug:
        _unique(db, Concept, v.id, data["slug"], exclude_id=c.id)
    for k in ("slug", "name", "kind", "description", "color"):
        if k in data:
            setattr(c, k, data[k])
    if "parent_id" in data:
        p = _get_concept(db, v.id, data["parent_id"])
        c.parent_id = p.id if p else None
    db.commit()
    return c


def delete_concept(db: Session, version_id: int, concept_id: int) -> None:
    v = _require_draft(db, version_id)
    c = _get_concept(db, v.id, concept_id)
    if not c:
        raise OntologyError("concept not found", status=404)
    db.delete(c)
    db.commit()


def add_attribute(db: Session, version_id: int, concept_id: int, data: dict) -> Attribute:
    v = _require_draft(db, version_id)
    c = _get_concept(db, v.id, concept_id)
    if not c:
        raise OntologyError("concept not found", status=404)
    if any(a.slug == data["slug"] for a in c.attributes):
        raise OntologyError(f"属性 slug 已存在：{data['slug']}", status=409)
    a = Attribute(
        version_id=v.id,
        concept_id=c.id,
        slug=data["slug"],
        name=data["name"],
        description=data.get("description"),
        datatype=data.get("datatype", "string"),
        unit=data.get("unit"),
        required=data.get("required", False),
        enum_values=data.get("enum_values"),
        min_value=data.get("min_value"),
        max_value=data.get("max_value"),
        evidence_id=data.get("evidence_id"),
    )
    db.add(a)
    db.commit()
    db.refresh(c)
    return a


def remove_attribute(db: Session, version_id: int, attribute_id: int) -> None:
    v = _require_draft(db, version_id)
    a = db.get(Attribute, attribute_id)
    if not a or a.version_id != v.id:
        raise OntologyError("attribute not found", status=404)
    db.delete(a)
    db.commit()


def add_term(db: Session, version_id: int, concept_id: int, data: dict) -> SemanticTerm:
    v = _require_draft(db, version_id)
    c = _get_concept(db, v.id, concept_id)
    if not c:
        raise OntologyError("concept not found", status=404)
    t = SemanticTerm(
        version_id=v.id,
        concept_id=c.id,
        term=data["term"],
        kind=data.get("kind", "alias"),
        scope_note=data.get("scope_note"),
        evidence_id=data.get("evidence_id"),
    )
    db.add(t)
    db.commit()
    return t


def _relation(db: Session, version_id: int, relation_id: int) -> Relation:
    r = db.get(Relation, relation_id)
    if not r or r.version_id != version_id:
        raise OntologyError("relation not found", status=404)
    return r


def create_relation(db: Session, version_id: int, data: dict) -> Relation:
    v = _require_draft(db, version_id)
    _unique(db, Relation, v.id, data["slug"])
    d = _get_concept(db, v.id, data.get("domain_id"))
    r_ = _get_concept(db, v.id, data.get("range_id"))
    r = Relation(
        version_id=v.id,
        slug=data["slug"],
        name=data["name"],
        kind=data.get("kind", "generic"),
        description=data.get("description"),
        domain_id=d.id if d else None,
        range_id=r_.id if r_ else None,
        min_cardinality=data.get("min_cardinality", 0),
        max_cardinality=data.get("max_cardinality"),
        confidence=data.get("confidence"),
        evidence_id=data.get("evidence_id"),
    )
    db.add(r)
    db.commit()
    return r


def update_relation(db: Session, version_id: int, relation_id: int, data: dict) -> Relation:
    v = _require_draft(db, version_id)
    r = _relation(db, v.id, relation_id)
    if "slug" in data and data["slug"] != r.slug:
        _unique(db, Relation, v.id, data["slug"], exclude_id=r.id)
    for k in ("slug", "name", "kind", "description", "min_cardinality", "max_cardinality", "confidence"):
        if k in data:
            setattr(r, k, data[k])
    for k in ("domain_id", "range_id"):
        if k in data:
            c = _get_concept(db, v.id, data[k])
            setattr(r, k, c.id if c else None)
    db.commit()
    return r


def delete_relation(db: Session, version_id: int, relation_id: int) -> None:
    v = _require_draft(db, version_id)
    db.delete(_relation(db, v.id, relation_id))
    db.commit()


def create_constraint(db: Session, version_id: int, data: dict) -> Constraint:
    v = _require_draft(db, version_id)
    _unique(db, Constraint, v.id, data["slug"])
    c = _get_concept(db, v.id, data.get("concept_id"))
    cn = Constraint(
        version_id=v.id,
        slug=data["slug"],
        name=data["name"],
        description=data.get("description"),
        type=data["type"],
        concept_id=c.id if c else None,
        spec=data.get("spec", {}),
        severity=data.get("severity", "error"),
        enabled=data.get("enabled", True),
        evidence_id=data.get("evidence_id"),
    )
    db.add(cn)
    db.commit()
    return cn


def delete_constraint(db: Session, version_id: int, constraint_id: int) -> None:
    v = _require_draft(db, version_id)
    cn = db.get(Constraint, constraint_id)
    if not cn or cn.version_id != v.id:
        raise OntologyError("constraint not found", status=404)
    db.delete(cn)
    db.commit()


def create_rule(db: Session, version_id: int, data: dict) -> Rule:
    v = _require_draft(db, version_id)
    _unique(db, Rule, v.id, data["slug"])
    r = Rule(
        version_id=v.id,
        slug=data["slug"],
        code=data["code"],
        name=data["name"],
        kind=data.get("kind", "threshold"),
        description=data.get("description"),
        when=data["when"],
        then=data["then"],
        scope=data.get("scope", {}),
        priority=data.get("priority", 100),
        enabled=data.get("enabled", True),
        evidence_id=data.get("evidence_id"),
    )
    db.add(r)
    db.commit()
    return r


def update_rule(db: Session, version_id: int, rule_id: int, data: dict) -> Rule:
    v = _require_draft(db, version_id)
    r = db.get(Rule, rule_id)
    if not r or r.version_id != v.id:
        raise OntologyError("rule not found", status=404)
    if "slug" in data and data["slug"] != r.slug:
        _unique(db, Rule, v.id, data["slug"], exclude_id=r.id)
    for k in ("slug", "code", "name", "kind", "description", "when", "then", "scope", "priority", "enabled"):
        if k in data:
            setattr(r, k, data[k])
    db.commit()
    return r


def delete_rule(db: Session, version_id: int, rule_id: int) -> None:
    v = _require_draft(db, version_id)
    r = db.get(Rule, rule_id)
    if not r or r.version_id != v.id:
        raise OntologyError("rule not found", status=404)
    db.delete(r)
    db.commit()


def capabilities_for_version(db: Session, version_id: int) -> list[Capability]:
    """版本下全部能力（按 id 稳定序）。供能力图编译器（app/capability）经 service 边界调用。"""
    return db.query(Capability).filter(Capability.version_id == version_id).order_by(Capability.id).all()


def find_instances_by_name(db: Session, version_id: int, name: str) -> list[OntologyInstance]:
    """按名字/业务主键模糊匹配版本下的实例（自然语言实体绑定用）。

    顺序：精确名 > 前缀名 > external_id 精确。无匹配返回空列表。
    """
    q = db.query(OntologyInstance).filter(OntologyInstance.version_id == version_id)
    exact = q.filter(OntologyInstance.name == name).all()
    if exact:
        return exact
    prefixed = q.filter(OntologyInstance.name.like(f"{name}%")).order_by(OntologyInstance.id).all()
    if prefixed:
        return prefixed
    return q.filter(OntologyInstance.external_id == name).all()


def create_capability(db: Session, version_id: int, data: dict) -> Capability:
    v = _require_draft(db, version_id)
    _unique(db, Capability, v.id, data["slug"])
    c = Capability(
        version_id=v.id,
        slug=data["slug"],
        name=data["name"],
        description=data.get("description"),
        inputs=data.get("inputs", []),
        outputs=data.get("outputs", []),
        steps=data.get("steps", []),
        depends_on_rules=data.get("depends_on_rules", []),
        depends_on_concepts=data.get("depends_on_concepts", []),
        evidence_id=data.get("evidence_id"),
    )
    db.add(c)
    db.commit()
    return c


def update_capability(db: Session, version_id: int, capability_id: int, data: dict) -> Capability:
    v = _require_draft(db, version_id)
    c = db.get(Capability, capability_id)
    if not c or c.version_id != v.id:
        raise OntologyError("capability not found", status=404)
    if "slug" in data and data["slug"] != c.slug:
        _unique(db, Capability, v.id, data["slug"], exclude_id=c.id)
    for k in ("slug", "name", "description", "inputs", "outputs", "steps", "depends_on_rules", "depends_on_concepts"):
        if k in data:
            setattr(c, k, data[k])
    db.commit()
    return c


def delete_capability(db: Session, version_id: int, capability_id: int) -> None:
    v = _require_draft(db, version_id)
    c = db.get(Capability, capability_id)
    if not c or c.version_id != v.id:
        raise OntologyError("capability not found", status=404)
    db.delete(c)
    db.commit()


# ---------- 实例 ----------


def create_instance(db: Session, version_id: int, data: dict) -> OntologyInstance:
    v = _require_draft(db, version_id)
    c = _get_concept(db, v.id, data["concept_id"])
    if not c:
        raise OntologyError("concept not found", status=404)
    inst = OntologyInstance(
        version_id=v.id,
        concept_id=c.id,
        external_id=data.get("external_id"),
        name=data["name"],
        attributes=data.get("attributes", {}),
        valid_from=_parse_dt(data.get("valid_from")),
        valid_to=_parse_dt(data.get("valid_to")),
        evidence_id=data.get("evidence_id"),
    )
    result = validate_instance(db, inst)
    if not result.ok:
        raise OntologyError("实例未通过约束校验", status=422, detail=result.to_dict())
    db.add(inst)
    db.commit()
    return inst


def update_instance(db: Session, version_id: int, instance_id: int, data: dict) -> OntologyInstance:
    v = _require_draft(db, version_id)
    inst = db.get(OntologyInstance, instance_id)
    if not inst or inst.version_id != v.id:
        raise OntologyError("instance not found", status=404)
    if "concept_id" in data:
        c = _get_concept(db, v.id, data["concept_id"])
        inst.concept_id = c.id if c else inst.concept_id
    for k in ("name", "external_id", "attributes"):
        if k in data:
            setattr(inst, k, data[k])
    for k in ("valid_from", "valid_to"):
        if k in data:
            setattr(inst, k, _parse_dt(data[k]))
    result = validate_instance(db, inst)
    if not result.ok:
        db.rollback()
        raise OntologyError("实例未通过约束校验", status=422, detail=result.to_dict())
    db.commit()
    return inst


def delete_instance(db: Session, version_id: int, instance_id: int) -> None:
    v = _require_draft(db, version_id)
    inst = db.get(OntologyInstance, instance_id)
    if not inst or inst.version_id != v.id:
        raise OntologyError("instance not found", status=404)
    db.delete(inst)
    db.commit()


def list_instances(
    db: Session, version_id: int, concept_slug: str | None = None, *, with_validation: bool = False
) -> list[OntologyInstance]:
    q = db.query(OntologyInstance).filter(OntologyInstance.version_id == version_id)
    if concept_slug:
        c = db.query(Concept).filter(Concept.version_id == version_id, Concept.slug == concept_slug).first()
        if not c:
            raise OntologyError("concept not found", status=404)
        q = q.filter(OntologyInstance.concept_id == c.id)
    return q.order_by(OntologyInstance.id).all()


def create_instance_relation(db: Session, version_id: int, data: dict) -> InstanceRelation:
    v = _require_draft(db, version_id)
    rel = db.get(Relation, data["relation_id"])
    if not rel or rel.version_id != v.id:
        raise OntologyError("relation type not found", status=404)
    src = db.get(OntologyInstance, data["source_id"])
    tgt = db.get(OntologyInstance, data["target_id"])
    if not src or not tgt or src.version_id != v.id or tgt.version_id != v.id:
        raise OntologyError("实例不存在", status=404)

    # domain / range 类型检查
    if rel.domain_id and src.concept_id != rel.domain_id and not _is_a(db, src.concept_id, rel.domain_id):
        raise OntologyError(f"关系 {rel.slug} 的 source 必须是 {rel.domain_id} 类型的实例", status=422)
    if rel.range_id and tgt.concept_id != rel.range_id and not _is_a(db, tgt.concept_id, rel.range_id):
        raise OntologyError(f"关系 {rel.slug} 的 target 必须是 {rel.range_id} 类型的实例", status=422)

    # max_cardinality
    if rel.max_cardinality is not None:
        n = (
            db.query(InstanceRelation)
            .filter(InstanceRelation.relation_id == rel.id, InstanceRelation.source_id == src.id)
            .count()
        )
        if n >= rel.max_cardinality:
            raise OntologyError(f"关系 {rel.slug} 的基数上限为 {rel.max_cardinality}", status=422)

    ir = InstanceRelation(
        version_id=v.id,
        relation_id=rel.id,
        source_id=src.id,
        target_id=tgt.id,
        kind=data.get("kind", "observed"),
        confidence=data.get("confidence"),
        evidence_id=data.get("evidence_id"),
    )
    db.add(ir)
    db.commit()
    return ir


def _is_a(db: Session, concept_id: int, ancestor_id: int, depth: int = 0) -> bool:
    """概念继承判断：concept_id 是否是 ancestor_id 或其子类。"""
    if concept_id == ancestor_id:
        return True
    if depth > 20:
        return False
    c = db.get(Concept, concept_id)
    return bool(c and c.parent_id and _is_a(db, c.parent_id, ancestor_id, depth + 1))


def list_instance_relations(db: Session, version_id: int, instance_id: int | None = None) -> list[InstanceRelation]:
    q = db.query(InstanceRelation).filter(InstanceRelation.version_id == version_id)
    if instance_id:
        q = q.filter((InstanceRelation.source_id == instance_id) | (InstanceRelation.target_id == instance_id))
    return q.order_by(InstanceRelation.id).all()


def _parse_dt(s):
    if not s:
        return None
    if isinstance(s, datetime):
        return s
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError as e:
        raise OntologyError(f"时间格式错误：{s}，需 ISO 8601") from e


# ---------- 证据 ----------


def create_evidence(db: Session, data: dict) -> Evidence:
    ev = Evidence(
        version_id=data.get("version_id"),
        document_id=data.get("document_id"),
        chunk_id=data.get("chunk_id"),
        page_number=data.get("page_number"),
        source_text=data["source_text"],
        extraction_method=data.get("extraction_method", "manual"),
        confidence=data.get("confidence"),
    )
    db.add(ev)
    db.commit()
    return ev


def list_evidence(db: Session, *, version_id: int | None = None, status: str | None = None) -> list[Evidence]:
    q = db.query(Evidence)
    if version_id:
        q = q.filter(Evidence.version_id == version_id)
    if status:
        q = q.filter(Evidence.review_status == status)
    return q.order_by(Evidence.id).all()


def review_evidence(db: Session, evidence_id: int, *, status: str, reviewed_by: str | None) -> Evidence:
    if status not in (REVIEW_ACCEPTED, REVIEW_REJECTED):
        raise OntologyError("status 必须是 accepted 或 rejected", status=400)
    ev = db.get(Evidence, evidence_id)
    if not ev:
        raise OntologyError("evidence not found", status=404)
    ev.review_status = status
    ev.reviewed_by = reviewed_by
    ev.reviewed_at = datetime.now()
    db.commit()
    return ev


# ---------- 校验与规则执行 ----------


def run_validation(db: Session, version_id: int) -> dict:
    if not get_version(db, version_id):
        raise OntologyError("version not found", status=404)
    return validate_version(db, version_id).to_dict()


def run_instance_validation(db: Session, version_id: int, instance_id: int) -> dict:
    inst = db.get(OntologyInstance, instance_id)
    if not inst or inst.version_id != version_id:
        raise OntologyError("instance not found", status=404)
    return validate_instance(db, inst).to_dict()


def rule_specs_for_version(db: Session, version_id: int, *, codes: list[str] | None = None) -> list[RuleSpec]:
    q = db.query(Rule).filter(Rule.version_id == version_id, Rule.enabled.is_(True))
    if codes:
        q = q.filter(Rule.code.in_(codes))
    return [
        RuleSpec(
            rule_id=r.id,
            code=r.code,
            name=r.name,
            when=r.when or {},
            then=r.then or {},
            scope=r.scope or {},
            priority=r.priority,
            enabled=r.enabled,
        )
        for r in q.all()
    ]


def apply_rules_for_version(
    db: Session, version_id: int, facts: dict, *, codes: list[str] | None = None
) -> list[RuleHit]:
    if not get_version(db, version_id):
        raise OntologyError("version not found", status=404)
    return apply_rules(rule_specs_for_version(db, version_id, codes=codes), facts)


def evaluate_rule(db: Session, rule_id: int, facts: dict) -> dict:
    r = db.get(Rule, rule_id)
    if not r:
        raise OntologyError("rule not found", status=404)
    return evaluate_single(
        RuleSpec(
            rule_id=r.id,
            code=r.code,
            name=r.name,
            when=r.when or {},
            then=r.then or {},
            scope=r.scope or {},
            priority=r.priority,
            enabled=r.enabled,
        ),
        facts,
    )
