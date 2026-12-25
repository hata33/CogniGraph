"""风险传导分析：路径扩展、置信度连乘、规则命中、环检测、API。"""

import pytest

from app.ontology import service as svc
from app.ontology.models import OntologyVersion
from app.ontology.propagation import propagate


def _build_chain(db, vid):
    """构建 08 文档的传导链示例：
    Enterprise(A 企业) -订单下降→ Event1 -影响→ Metric(收入) -影响→ Metric2(现金流)
    observed 关系（控股）不参与传导。"""
    ent = svc.create_concept(db, vid, {"slug": "Enterprise", "name": "投资企业"})
    _ = svc.add_attribute(
        db, vid, ent.id, {"slug": "debt_ratio", "name": "资产负债率", "datatype": "percent", "max_value": 1}
    )
    ev = svc.create_concept(db, vid, {"slug": "OrderDrop", "name": "订单下降", "kind": "event"})
    rev = svc.create_concept(db, vid, {"slug": "Revenue", "name": "营业收入", "kind": "metric"})
    cash = svc.create_concept(db, vid, {"slug": "CashFlow", "name": "现金流", "kind": "metric"})
    debt = svc.create_concept(db, vid, {"slug": "DebtRisk", "name": "偿债风险", "kind": "rule_concept"})

    post = svc.create_relation(db, vid, {"slug": "may_cause", "name": "可能导致", "kind": "causal_hypothesis"})
    own = svc.create_relation(db, vid, {"slug": "owns", "name": "控股", "kind": "ownership", "confidence": 0.9})

    a = svc.create_instance(db, vid, {"concept_id": ent.id, "name": "A 企业", "attributes": {"debt_ratio": 0.9}})
    e1 = svc.create_instance(db, vid, {"concept_id": ev.id, "name": "核心客户订单下降", "attributes": {"drop": 30}})
    e2 = svc.create_instance(db, vid, {"concept_id": rev.id, "name": "营业收入下降", "attributes": {"drop": 20}})
    e3 = svc.create_instance(db, vid, {"concept_id": cash.id, "name": "现金流承压", "attributes": {"drop": 5}})
    e4 = svc.create_instance(db, vid, {"concept_id": debt.id, "name": "偿债风险", "attributes": {}})

    # 传导链：订单 → 收入 → 现金流 → 偿债（置信度逐段）
    svc.create_instance_relation(
        db, vid, {"relation_id": post.id, "source_id": a.id, "target_id": e1.id, "confidence": 0.9}
    )
    svc.create_instance_relation(
        db, vid, {"relation_id": post.id, "source_id": e1.id, "target_id": e2.id, "confidence": 0.8}
    )
    svc.create_instance_relation(
        db, vid, {"relation_id": post.id, "source_id": e2.id, "target_id": e3.id, "confidence": 0.5}
    )
    svc.create_instance_relation(
        db, vid, {"relation_id": post.id, "source_id": e3.id, "target_id": e4.id, "confidence": 0.4}
    )
    # observed 干扰项：A 控股 B（不应出现在传导路径里）
    svc.create_instance_relation(db, vid, {"relation_id": own.id, "source_id": a.id, "target_id": e4.id})
    return {"a": a, "e1": e1, "e2": e2, "e3": e3, "e4": e4, "post": post, "own": own, "ent": ent}


@pytest.fixture
def chain(db):
    o = svc.create_ontology(db, name="传导测试", slug="prop", description=None, domain=None, created_by=None)
    vid = db.query(OntologyVersion).filter(OntologyVersion.ontology_id == o.id).one().id
    ids = _build_chain(db, vid)
    # 规则：现金流承压 → HIGH 预警
    svc.create_rule(
        db,
        vid,
        {
            "slug": "cash_warn",
            "code": "CASH_001",
            "name": "现金流预警",
            "when": {"attr": "drop", "op": "exists"},
            "then": {"level": "HIGH", "action": "CREATE_WARNING", "message": "现金流承压"},
        },
    )
    return vid, ids


def test_propagation_chain_with_confidence_decay(db, chain):
    vid, ids = chain
    r = propagate(db, vid, ids["a"].id)
    assert r.root.name == "A 企业"
    assert r.nodes_expanded >= 4
    # observed(控股) 不进入传导路径
    assert all(n.via_kind != "ownership" for p in r.paths for n in p.path)
    # 最长链：A → 订单 → 收入 → 现金流 → 偿债（4 段）
    deepest = max(r.paths, key=lambda p: len(p.path))
    assert [n.name for n in deepest.path] == ["A 企业", "核心客户订单下降", "营业收入下降", "现金流承压", "偿债风险"]
    # 置信度连乘：0.9*0.8*0.5*0.4 = 0.144
    assert deepest.path_confidence == pytest.approx(0.9 * 0.8 * 0.5 * 0.4)
    # 排序：触发规则的路径优先
    assert r.paths[0].triggered is True
    cash_path = next(p for p in r.paths if any("现金流" in n.name for n in p.path))
    assert cash_path.triggered and cash_path.levels == ["HIGH"]
    cash_node = next(n for n in cash_path.path if "现金流" in n.name)
    assert cash_node.rule_hits[0]["code"] == "CASH_001"
    assert all(p.path_confidence is not None for p in r.paths)


def test_propagation_max_depth_and_cycle(db, chain):
    vid, ids = chain
    # 环：偿债 → 订单下降（传导假设）
    post = ids["post"]
    svc.create_instance_relation(
        db, vid, {"relation_id": post.id, "source_id": ids["e4"].id, "target_id": ids["e1"].id, "confidence": 0.3}
    )
    r = propagate(db, vid, ids["a"].id)
    # 环被检测并停止扩展：最长链不超过 max_depth+1 个节点
    assert all(len(p.path) <= 5 for p in r.paths)
    assert any("传导环" in w for w in r.warnings)
    with pytest.raises(svc.OntologyError):
        propagate(db, vid, ids["a"].id, max_depth=9)


def test_propagation_include_kinds_filter(db, chain):
    vid, ids = chain
    # 只看依赖 → causal 与 ownership 都不参与 → 无路径
    r = propagate(db, vid, ids["a"].id, include_kinds=("dependency",))
    assert r.paths == [] and r.nodes_expanded == 0
    # 显式包含 ownership → 控股关系也参与传导
    r2 = propagate(db, vid, ids["a"].id, include_kinds=("causal_hypothesis", "ownership", "dependency"))
    assert r2.paths and any(n.via_kind == "ownership" for p in r2.paths for n in p.path)


def test_propagation_root_rules_fire(db, chain):
    """根节点自身也可能触发规则（规则对根实例的属性评估）。"""
    vid, ids = chain
    svc.create_rule(
        db,
        vid,
        {
            "slug": "ent_warn",
            "code": "ENT_001",
            "name": "企业负债预警",
            "when": {"attr": "debt_ratio", "op": ">", "value": 0.75},
            "then": {"level": "CRITICAL", "action": "CREATE_WARNING"},
        },
    )
    r = propagate(db, vid, ids["a"].id)
    assert r.root.rule_hits and r.root.rule_hits[0]["code"] == "ENT_001"
    assert any("CRITICAL" in p.levels for p in r.paths)


def test_propagation_instance_not_found(db, chain):
    vid, _ = chain
    with pytest.raises(svc.OntologyError) as e:
        propagate(db, vid, 9999)
    assert e.value.status == 404


# ---------- API ----------


def test_propagate_api(client, db, gateway):
    o = svc.create_ontology(db, name="传导API", slug="propapi", description=None, domain=None, created_by=None)
    vid = db.query(OntologyVersion).filter(OntologyVersion.ontology_id == o.id).one().id
    ent = svc.create_concept(db, vid, {"slug": "Enterprise", "name": "企业"})
    evt = svc.create_concept(db, vid, {"slug": "Event", "name": "事件", "kind": "event"})
    post = svc.create_relation(db, vid, {"slug": "may_cause", "name": "p", "kind": "causal_hypothesis"})
    a = svc.create_instance(db, vid, {"concept_id": ent.id, "name": "A", "attributes": {}})
    b = svc.create_instance(db, vid, {"concept_id": evt.id, "name": "B", "attributes": {}})
    svc.create_instance_relation(
        db, vid, {"relation_id": post.id, "source_id": a.id, "target_id": b.id, "confidence": 0.7}
    )

    r = client.post("/api/ontology/propagate", json={"version_id": vid, "instance_id": a.id, "max_depth": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["root"]["name"] == "A" and len(body["paths"]) == 1
    assert body["paths"][0]["path_confidence"] == pytest.approx(0.7)
    assert client.post("/api/ontology/propagate", json={"version_id": vid, "instance_id": 999}).status_code == 404
    assert (
        client.post(
            "/api/ontology/propagate", json={"version_id": vid, "instance_id": a.id, "max_depth": 10}
        ).status_code
        == 422
    )
