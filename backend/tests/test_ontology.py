"""本体：版本状态机、结构校验、实例约束校验、规则应用、证据审核、Diff。"""

import pytest

from app.ontology import service as svc
from app.ontology.models import VERSION_ARCHIVED, VERSION_DRAFT, VERSION_PUBLISHED, Concept, OntologyVersion
from app.ontology.rules import RuleSpec, apply_rules
from app.ontology.service import OntologyError
from app.ontology.validator import Issue, validate_condition_tree, validate_instance, validate_version

# ---------- fixtures ----------


@pytest.fixture
def ont(db):
    return svc.create_ontology(
        db, name="投资企业管理", slug="investment", description=None, domain="investment", created_by="tester"
    )


@pytest.fixture
def vid(db, ont):
    return db.query(OntologyVersion).filter(OntologyVersion.ontology_id == ont.id).one().id


def _concept(db, vid, slug, name=None, kind="entity", **kw):
    return svc.create_concept(db, vid, {"slug": slug, "name": name or slug, "kind": kind, **kw})


def _attr(db, vid, cid, slug, datatype="string", **kw):
    return svc.add_attribute(db, vid, cid, {"slug": slug, "name": slug, "datatype": datatype, **kw})


def _rule(db, vid, slug, code, when, then, **kw):
    return svc.create_rule(db, vid, {"slug": slug, "code": code, "name": slug, "when": when, "then": then, **kw})


def _build_enterprise_model(db, vid):
    """投资企业领域的最小模型，供多处复用。"""
    ent = _concept(db, vid, "Enterprise", "投资企业")
    _attr(db, vid, ent.id, "name", required=True)
    _attr(db, vid, ent.id, "debt_ratio", "percent", min_value=0, max_value=1, unit="ratio")
    _attr(db, vid, ent.id, "revenue", "money", unit="万元")
    _attr(db, vid, ent.id, "net_profit", "money", unit="万元")
    _attr(db, vid, ent.id, "level", "enum", enum_values=["A", "B", "C"])

    metric = _concept(db, vid, "Metric", "财务指标", kind="metric", parent_id=ent.id)
    event = _concept(db, vid, "Event", "经营事件", kind="event")

    r_own = svc.create_relation(
        db,
        vid,
        {
            "slug": "owns",
            "name": "控股",
            "kind": "ownership",
            "domain_id": ent.id,
            "range_id": ent.id,
            "max_cardinality": 1,
        },
    )
    svc.create_relation(
        db,
        vid,
        {
            "slug": "may_cause",
            "name": "可能导致",
            "kind": "causal_hypothesis",
            "domain_id": event.id,
            "range_id": metric.id,
            "confidence": 0.6,
        },
    )

    svc.create_constraint(
        db,
        vid,
        {
            "slug": "ent_required",
            "name": "企业必填",
            "type": "required",
            "concept_id": ent.id,
            "spec": {"attributes": ["name", "debt_ratio"]},
        },
    )
    svc.create_constraint(
        db,
        vid,
        {
            "slug": "profit_le_revenue",
            "name": "利润不超收入",
            "type": "integrity",
            "concept_id": ent.id,
            "spec": {"expression": "net_profit <= revenue"},
            "severity": "warning",
        },
    )

    _rule(
        db,
        vid,
        "debt_warning",
        "FINANCIAL_RISK_001",
        {"attr": "debt_ratio", "op": ">", "value": 0.75},
        {"level": "HIGH", "action": "CREATE_WARNING", "message": "资产负债率超过预警线"},
        priority=10,
    )
    _rule(
        db,
        vid,
        "revenue_drop",
        "FINANCIAL_RISK_002",
        {"attr": "revenue", "op": "<", "value": 1000},
        {"level": "MEDIUM", "action": "WATCH"},
        scope={"industry": "制造业"},
        priority=20,
    )
    svc.add_term(db, vid, ent.id, {"term": "被投企业", "kind": "synonym", "scope_note": "与「投资企业」同义"})
    svc.add_term(db, vid, ent.id, {"term": "营业收入", "kind": "calc_scope", "scope_note": "年度累计，不含税"})
    return {"ent": ent, "metric": metric, "event": event, "owns": r_own}


# ---------- 本体与版本 ----------


def test_create_ontology_makes_draft(db):
    o = svc.create_ontology(db, name="A", slug="a", description=None, domain=None, created_by=None)
    v = db.query(OntologyVersion).filter(OntologyVersion.ontology_id == o.id).one()
    assert v.status == VERSION_DRAFT and v.version_label == "0.1.0"


def test_duplicate_ontology_rejected(db, ont):
    with pytest.raises(OntologyError) as e:
        svc.create_ontology(db, name="A", slug="investment", description=None, domain=None, created_by=None)
    assert e.value.status == 409


def test_writes_rejected_on_published(db, vid):
    _build_enterprise_model(db, vid)
    v, _ = svc.publish_version(db, vid, published_by="boss")
    assert v.status == VERSION_PUBLISHED
    with pytest.raises(OntologyError) as e:
        svc.create_concept(db, vid, {"slug": "X", "name": "X"})
    assert e.value.status == 409


def test_publish_requires_valid_structure(db, vid):
    c = _concept(db, vid, "Alone")
    svc.create_relation(db, vid, {"slug": "dangling", "name": "x", "domain_id": c.id})  # 缺 range
    with pytest.raises(OntologyError) as e:
        svc.publish_version(db, vid, published_by=None)
    assert e.value.status == 422
    codes = {i["code"] for i in e.value.detail["issues"]}
    assert "relation.bad_range" in codes


def test_publish_archives_previous_and_derive_copies(db, vid, ont):
    m = _build_enterprise_model(db, vid)
    v1, _ = svc.publish_version(db, vid, published_by="boss")
    assert v1.status == VERSION_PUBLISHED

    v2 = svc.derive_version(db, ont.id, notes="加一个事件", created_by="me")
    assert v2.status == VERSION_DRAFT and v2.parent_version_id == v1.id
    assert v2.version_label == "0.1.1"

    # 元素深拷贝
    concepts = db.query(Concept).filter(Concept.version_id == v2.id).all()
    assert {c.slug for c in concepts} == {"Enterprise", "Metric", "Event"}
    ent2 = next(c for c in concepts if c.slug == "Enterprise")
    assert ent2.id != m["ent"].id
    assert len(ent2.attributes) == 5
    metric2 = next(c for c in concepts if c.slug == "Metric")
    assert metric2.parent_id == ent2.id  # 继承关系被正确重映射
    assert len(ent2.terms) == 2
    assert db.query(svc.Rule).filter(svc.Rule.version_id == v2.id).count() == 2
    assert db.query(svc.Capability).filter(svc.Capability.version_id == v2.id).count() == 0

    # 不允许两个 draft
    with pytest.raises(OntologyError):
        svc.derive_version(db, ont.id, notes=None, created_by=None)

    # 第二次发布归档旧版本
    svc.publish_version(db, v2.id, published_by="boss")
    assert db.get(OntologyVersion, v1.id).status == VERSION_ARCHIVED
    assert db.get(OntologyVersion, v2.id).status == VERSION_PUBLISHED


def test_diff_versions(db, vid, ont):
    _build_enterprise_model(db, vid)
    v1, _ = svc.publish_version(db, vid, published_by=None)
    v2 = svc.derive_version(db, ont.id, notes=None, created_by=None)
    # 刚派生、未改动：diff 必须为空（跨表 ID 已换成 slug 比较，不受深拷贝影响）
    empty = svc.diff_versions(db, v1.id, v2.id)
    assert all(not v for group in ("added", "removed", "changed") for v in empty[group].values())

    svc.update_concept(
        db,
        v2.id,
        db.query(Concept).filter(Concept.version_id == v2.id, Concept.slug == "Event").one().id,
        {"description": "changed"},
    )
    svc.create_concept(db, v2.id, {"slug": "New", "name": "New"})
    svc.delete_rule(
        db,
        v2.id,
        db.query(svc.Rule).filter(svc.Rule.version_id == v2.id, svc.Rule.code == "FINANCIAL_RISK_002").one().id,
    )

    d = svc.diff_versions(db, v1.id, v2.id)
    assert d["added"]["concepts"] == ["New"]
    assert "Event" in d["changed"]["concepts"]
    assert d["removed"]["rules"] == ["revenue_drop"]
    assert d["added"]["rules"] == []
    assert d["changed"]["concepts"]["Event"]["description"]["b"] == "changed"

    with pytest.raises(OntologyError):
        svc.diff_versions(db, v1.id, 9999)


# ---------- 结构校验 ----------


def test_validate_version_catches_cycles_and_refs(db, vid):
    a = _concept(db, vid, "A")
    b = _concept(db, vid, "B", parent_id=a.id)
    c = _concept(db, vid, "C", parent_id=b.id)
    svc.update_concept(db, vid, a.id, {"parent_id": c.id})  # 环
    svc.create_relation(
        db, vid, {"slug": "bad_kind", "name": "x", "kind": "nonsense", "domain_id": a.id, "range_id": b.id}
    )
    svc.create_relation(
        db, vid, {"slug": "no_conf", "name": "y", "kind": "causal_hypothesis", "domain_id": a.id, "range_id": b.id}
    )
    svc.create_relation(
        db,
        vid,
        {
            "slug": "bad_card",
            "name": "z",
            "domain_id": a.id,
            "range_id": b.id,
            "min_cardinality": 3,
            "max_cardinality": 1,
        },
    )
    svc.create_rule(
        db, vid, {"slug": "r", "code": "R", "name": "r", "when": {"attr": "x", "op": "regex", "value": 1}, "then": {}}
    )

    res = validate_version(db, vid)
    codes = {i.code for i in res.errors()}
    assert {
        "concept.inheritance_cycle",
        "relation.bad_kind",
        "relation.hypothesis_needs_confidence",
        "relation.bad_cardinality",
        "rule.bad_operator",
    } <= codes
    assert not res.ok


def test_validate_version_clean(db, vid):
    _build_enterprise_model(db, vid)
    res = validate_version(db, vid)
    assert res.ok, res.to_dict()


def test_capability_validation(db, vid):
    _build_enterprise_model(db, vid)
    good = {
        "slug": "solvency_analysis",
        "name": "偿债风险分析",
        "inputs": [{"name": "enterprise_id", "type": "string", "required": True}],
        "outputs": [{"name": "risk_level", "type": "enum"}],
        "steps": [
            {"id": "load", "uses": "tool.financial.query", "with": {"eid": "$input.enterprise_id"}},
            {
                "id": "rules",
                "uses": "builtin.rule_set",
                "with": {"rules": ["FINANCIAL_RISK_001"], "facts": "$steps.load"},
            },
            {"id": "report", "uses": "llm.summarize", "with": {"hits": "$steps.rules"}},
        ],
        "depends_on_rules": ["debt_warning"],
        "depends_on_concepts": ["Enterprise"],
    }
    svc.create_capability(db, vid, good)
    assert validate_version(db, vid).ok

    svc.create_capability(
        db,
        vid,
        {
            "slug": "broken",
            "name": "x",
            "steps": [
                {"id": "a", "uses": "magic.thing", "with": {"x": "$steps.later"}},
                {"id": "a", "uses": "builtin.x"},
                {"uses": "builtin.y"},
                {"id": "later", "uses": "capability.broken"},
            ],
            "depends_on_rules": ["nope"],
            "depends_on_concepts": ["nope"],
        },
    )
    codes = {i.code for i in validate_version(db, vid).errors()}
    assert {
        "capability.bad_uses",
        "capability.dangling_ref",
        "capability.duplicate_step_id",
        "capability.step_no_id",
        "capability.self_reference",
        "capability.dangling_rule",
        "capability.dangling_concept",
    } <= codes


def test_capability_dangling_ref_only_forward(db, vid):
    """引用后面定义的步骤算悬空；引用前面的算合法。"""
    svc.create_capability(
        db,
        vid,
        {
            "slug": "c",
            "name": "c",
            "steps": [
                {"id": "a", "uses": "builtin.a"},
                {"id": "b", "uses": "builtin.b", "with": {"x": "$steps.a", "y": "$steps.c"}},
                {"id": "c", "uses": "builtin.c"},
            ],
        },
    )
    codes = [i.code for i in validate_version(db, vid).errors()]
    assert codes == ["capability.dangling_ref"]


def test_condition_tree_direct():
    issues: list[Issue] = []
    assert validate_condition_tree({"all": [{"attr": "a", "op": ">", "value": 1}]}, "p", issues) and not issues
    assert not validate_condition_tree({"any": []}, "p", issues)
    assert not validate_condition_tree({"attr": "a", "op": "between", "value": 1}, "p", issues)
    assert not validate_condition_tree({"foo": 1}, "p", issues)
    assert len(issues) == 3


# ---------- 实例与约束 ----------


def test_instance_validates_on_create(db, vid):
    m = _build_enterprise_model(db, vid)
    ok = svc.create_instance(
        db,
        vid,
        {
            "concept_id": m["ent"].id,
            "name": "A 企业",
            "external_id": "E1",
            "attributes": {"name": "A 企业", "debt_ratio": 0.78, "revenue": 8000, "net_profit": 300, "level": "A"},
            "valid_from": "2026-10-01T00:00:00",
        },
    )
    d = svc.instance_to_dict(ok, with_validation=True, db=db)
    assert d["validation"]["ok"] is True

    bad = {
        "concept_id": m["ent"].id,
        "name": "B 企业",
        "attributes": {"debt_ratio": 1.5, "level": "Z", "revenue": "many", "net_profit": 500},
    }
    with pytest.raises(OntologyError) as e:
        svc.create_instance(db, vid, bad)
    assert e.value.status == 422
    codes = {i["code"] for i in e.value.detail["issues"]}
    assert {
        "attribute.above_max",
        "attribute.datatype",
        "attribute.required",
        "constraint.required",
        "constraint.integrity",
    } <= codes


def test_instance_update_rolls_back_on_invalid(db, vid):
    m = _build_enterprise_model(db, vid)
    i = svc.create_instance(
        db, vid, {"concept_id": m["ent"].id, "name": "A", "attributes": {"name": "A", "debt_ratio": 0.5}}
    )
    with pytest.raises(OntologyError):
        svc.update_instance(db, vid, i.id, {"attributes": {"name": "A", "debt_ratio": 2}})
    db.refresh(i)
    assert i.attributes["debt_ratio"] == 0.5


def test_validate_instance_edge_cases(db, vid):
    c = _concept(db, vid, "X")
    _attr(db, vid, c.id, "flag", "boolean")
    _attr(db, vid, c.id, "d", "date")
    _attr(db, vid, c.id, "e", "enum", enum_values=["p", "q"])
    _attr(db, vid, c.id, "n", "number")
    svc.create_constraint(
        db,
        vid,
        {
            "slug": "rng",
            "name": "range",
            "type": "range",
            "concept_id": c.id,
            "spec": {"attributes": {"n": {"min": 0, "max": 10}}},
        },
    )
    svc.create_constraint(
        db,
        vid,
        {
            "slug": "dt",
            "name": "dt",
            "type": "datatype",
            "concept_id": c.id,
            "spec": {"attributes": {"flag": "boolean"}},
        },
    )
    svc.create_constraint(
        db,
        vid,
        {
            "slug": "dis",
            "name": "dis",
            "type": "range",
            "concept_id": c.id,
            "spec": {"attributes": {"n": {"max": 1}}},
            "enabled": False,
        },
    )
    svc.create_constraint(
        db,
        vid,
        {
            "slug": "bad_expr",
            "name": "bad",
            "type": "integrity",
            "concept_id": c.id,
            "spec": {"expression": "__import__('os').system('1')"},
        },
    )
    svc.create_constraint(
        db,
        vid,
        {"slug": "syntax", "name": "syn", "type": "integrity", "concept_id": c.id, "spec": {"expression": "n =="}},
    )
    svc.create_constraint(
        db,
        vid,
        {
            "slug": "unresolvable",
            "name": "un",
            "type": "integrity",
            "concept_id": c.id,
            "spec": {"expression": "n < missing_field"},
        },
    )

    inst = svc.OntologyInstance(
        concept_id=c.id, name="i", attributes={"flag": True, "d": "2026-01-01", "e": "p", "n": 5}
    )
    res = validate_instance(db, inst)
    codes = {i.code for i in res.issues}
    assert codes == {"constraint.integrity"} and len(res.issues) == 3  # 三个 integrity 都失败，但不崩溃
    assert all(i.severity == "error" for i in res.issues)

    inst.attributes = {"flag": 1, "d": 20260101, "e": "zzz", "n": "5"}
    res = validate_instance(db, inst)
    codes = {i.code for i in res.issues}
    assert {"attribute.datatype", "constraint.datatype"} <= codes


def test_unknown_concept(db, vid):
    inst = svc.OntologyInstance(concept_id=9999, name="x", attributes={})
    assert not validate_instance(db, inst).ok


def test_instance_relations_domain_range_and_cardinality(db, vid):
    m = _build_enterprise_model(db, vid)
    ent = m["ent"]
    a = svc.create_instance(
        db, vid, {"concept_id": ent.id, "name": "A", "attributes": {"name": "A", "debt_ratio": 0.1}}
    )
    b = svc.create_instance(
        db, vid, {"concept_id": ent.id, "name": "B", "attributes": {"name": "B", "debt_ratio": 0.1}}
    )
    c = svc.create_instance(
        db, vid, {"concept_id": ent.id, "name": "C", "attributes": {"name": "C", "debt_ratio": 0.1}}
    )
    ev = svc.create_instance(db, vid, {"concept_id": m["event"].id, "name": "订单下降", "attributes": {}})

    svc.create_instance_relation(db, vid, {"relation_id": m["owns"].id, "source_id": a.id, "target_id": b.id})
    with pytest.raises(OntologyError) as e:  # 基数上限 1
        svc.create_instance_relation(db, vid, {"relation_id": m["owns"].id, "source_id": a.id, "target_id": c.id})
    assert e.value.status == 422
    with pytest.raises(OntologyError) as e:  # domain 类型不符
        svc.create_instance_relation(db, vid, {"relation_id": m["owns"].id, "source_id": ev.id, "target_id": b.id})
    assert "source" in str(e.value)

    rels = svc.list_instance_relations(db, vid, instance_id=a.id)
    assert len(rels) == 1


def test_instance_relation_accepts_subclass(db, vid):
    """Metric 是 Enterprise 的子类，所以 owns 的 source 可以是 Metric 实例。"""
    m = _build_enterprise_model(db, vid)
    a = svc.create_instance(
        db, vid, {"concept_id": m["ent"].id, "name": "A", "attributes": {"name": "A", "debt_ratio": 0.1}}
    )
    met = svc.create_instance(db, vid, {"concept_id": m["metric"].id, "name": "M", "attributes": {}})
    svc.create_instance_relation(db, vid, {"relation_id": m["owns"].id, "source_id": met.id, "target_id": a.id})
    assert len(svc.list_instance_relations(db, vid)) == 1


def test_instance_unique_external_id(db, vid):
    c = _concept(db, vid, "X")
    svc.create_instance(db, vid, {"concept_id": c.id, "name": "1", "external_id": "E1", "attributes": {}})
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        svc.create_instance(db, vid, {"concept_id": c.id, "name": "2", "external_id": "E1", "attributes": {}})
    db.rollback()


def test_bad_datetime(db, vid):
    c = _concept(db, vid, "X")
    with pytest.raises(OntologyError) as e:
        svc.create_instance(db, vid, {"concept_id": c.id, "name": "1", "valid_from": "yesterday"})
    assert "ISO" in str(e.value)


# ---------- 规则执行 ----------


def test_apply_rules_for_version(db, vid):
    _build_enterprise_model(db, vid)
    facts = {"debt_ratio": 0.78, "revenue": 500, "industry": "制造业"}
    hits = svc.apply_rules_for_version(db, vid, facts)
    assert [h.code for h in hits] == ["FINANCIAL_RISK_001", "FINANCIAL_RISK_002"]
    assert hits[0].action == "CREATE_WARNING"

    assert [h.code for h in svc.apply_rules_for_version(db, vid, facts | {"industry": "金融业"})] == [
        "FINANCIAL_RISK_001"
    ]
    assert [h.code for h in svc.apply_rules_for_version(db, vid, facts, codes=["FINANCIAL_RISK_002"])] == [
        "FINANCIAL_RISK_002"
    ]

    d = svc.evaluate_rule(db, hits[0].rule_id, {"debt_ratio": 0.5})
    assert d == {
        "code": "FINANCIAL_RISK_001",
        "hit": False,
        "matched": [],
        "missing_attrs": [],
        "in_scope": True,
        "then": None,
    }

    with pytest.raises(OntologyError):
        svc.apply_rules_for_version(db, 999, {})


def test_apply_rules_pure_function_with_rule_spec():
    """apply_rules 不依赖 DB：RuleSpec 直接构造。"""
    rules = [
        RuleSpec(rule_id=None, code="X", name="X", when={"attr": "a", "op": ">", "value": 1}, then={"level": "LOW"})
    ]
    assert apply_rules(rules, {"a": 2})[0].level == "LOW"


# ---------- 证据 ----------


def test_evidence_review_flow(db, vid):
    _build_enterprise_model(db, vid)
    ev = svc.create_evidence(
        db,
        {
            "version_id": vid,
            "source_text": "资产负债率超过 75% 应预警",
            "extraction_method": "llm",
            "confidence": 0.9,
            "page_number": 3,
        },
    )
    assert ev.review_status == "pending"
    assert [e.id for e in svc.list_evidence(db, status="pending")] == [ev.id]

    with pytest.raises(OntologyError):
        svc.review_evidence(db, ev.id, status="maybe", reviewed_by=None)
    svc.review_evidence(db, ev.id, status="accepted", reviewed_by="reviewer")
    db.refresh(ev)
    assert ev.review_status == "accepted" and ev.reviewed_by == "reviewer" and ev.reviewed_at is not None
    assert svc._evidence(ev)["reviewed_by"] == "reviewer"
    assert svc.list_evidence(db, status="pending") == []
    assert len(svc.list_evidence(db, version_id=vid)) == 1

    with pytest.raises(OntologyError):
        svc.review_evidence(db, 999, status="accepted", reviewed_by=None)


def test_concept_carries_evidence(db, vid):
    ev = svc.create_evidence(db, {"version_id": vid, "source_text": "投资企业是指……", "extraction_method": "llm"})
    c = svc.create_concept(db, vid, {"slug": "E", "name": "E", "evidence_id": ev.id})
    d = svc.concept_to_dict(c)
    assert d["evidence"]["source_text"].startswith("投资企业") and d["evidence"]["review_status"] == "pending"


# ---------- 404 / 409 ----------


def test_not_found_and_conflict(db, vid):
    _concept(db, vid, "Dup")
    with pytest.raises(OntologyError) as e:
        _concept(db, vid, "Dup")
    assert e.value.status == 409
    with pytest.raises(OntologyError) as e:
        svc.create_rule(db, vid, {"slug": "r", "code": "R", "name": "r", "when": {}, "then": {}})
        svc.update_rule(db, vid, 999, {"name": "x"})
    assert e.value.status == 404
    with pytest.raises(OntologyError):
        svc.create_relation(db, vid, {"slug": "r", "name": "r", "domain_id": 999})
    with pytest.raises(OntologyError):
        svc.derive_version(db, 999, notes=None, created_by=None)


def test_delete_cascades(db, vid):
    from app.ontology.models import Attribute, SemanticTerm

    c = _concept(db, vid, "X")
    a = _attr(db, vid, c.id, "f")
    svc.add_term(db, vid, c.id, {"term": "t"})
    svc.delete_concept(db, vid, c.id)
    assert db.get(Concept, c.id) is None
    assert db.get(Attribute, a.id) is None
    assert db.query(SemanticTerm).count() == 0
