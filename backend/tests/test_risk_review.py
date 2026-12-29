"""季度风险清单（PRD BR-02/BR-03）的验收测试。

PRD 验收要求：每家企业列明建议等级、触发条件、关键数值、适用条款及原文出处；
缺少证据不得判定安全；清单区分立即处理与持续关注；系统建议与人工决定分离。
"""

import pytest

from app.ontology import service as svc
from app.ontology.service import OntologyError
from app.risk.review import build_exposure_report, build_review
from examples.enterprise_risk.scripts.seed_risk_knowledge import seed_risk_knowledge


@pytest.fixture
def risk(db):
    _, vid, idx = seed_risk_knowledge(db)
    return vid, idx


def _by_name(review, name):
    return next(e for e in review["enterprises"] if e["name"] == name)


# ---------- BR-02：分级清单 ----------


def test_review_high_risk_comes_first(db, risk):
    """清单按等级排序：HIGH 在前，MEDIUM 次之，INFO 在后。"""
    vid, _ = risk
    r = build_review(db, vid)
    levels = [e["level"] for e in r["enterprises"]]
    assert levels == sorted(levels, key={"HIGH": 0, "MEDIUM": 1, "INFO": 2, "REVIEW_REQUIRED": 3}.get)
    solar = _by_name(r, "晨曦新能源有限公司")
    assert solar["level"] == "HIGH"
    assert r["level_counts"]["HIGH"] == 2  # 新能源 + 云岭


def test_review_row_carries_full_traceability(db, risk):
    """BR-02：每行带触发条件、关键数值、条款依据与证据出处。"""
    vid, _ = risk
    r = build_review(db, vid)
    solar = _by_name(r, "晨曦新能源有限公司")
    hit = next(h for h in solar["rule_hits"] if h["code"] == "FINANCIAL_RISK_HIGH_DEBT")
    assert "debt_ratio > 0.75" in hit["matched"]
    assert hit["facts_used"]["debt_ratio"] == 0.78
    assert "第五条" in hit["then"]["basis"]
    assert solar["evidence"] and "02-chenxi-solar" in solar["evidence"][0]["source_text"]


def test_review_watch_and_exception_levels(db, risk):
    """生物医药 MEDIUM；融资租赁例外复核提示也进清单。"""
    vid, _ = risk
    r = build_review(db, vid)
    bio = _by_name(r, "晨曦生物医药有限公司")
    assert bio["level"] == "MEDIUM"
    assert any(h["code"] == "FINANCIAL_RISK_WATCH" for h in bio["rule_hits"])
    leasing = _by_name(r, "晨曦融资租赁有限公司")
    assert leasing["level"] == "MEDIUM"
    assert any(h["code"] == "FINANCIAL_RISK_INDUSTRY_EXCEPTION" for h in leasing["rule_hits"])


def test_review_suggested_action_is_advice_not_decision(db, risk):
    """系统建议须标注需人工确认；高风险建议带 10 工作日期限依据。"""
    vid, _ = risk
    r = build_review(db, vid)
    solar = _by_name(r, "晨曦新能源有限公司")
    act = next(a for a in solar["suggested_actions"] if a["action"] == "SPECIAL_ANALYSIS_REQUIRED")
    assert act["deadline_workdays"] == 10
    assert "第七条" in act["basis"]
    assert "人工确认" in act["note"]
    assert "人工确认" in r["disclaimer"]


def test_review_requires_published_version(db, risk):
    """清单只基于 published 版本生成（业务口径冻结）。"""
    vid, _ = risk
    # draft 版本必须被拒绝
    from app.ontology.models import OntologyVersion

    o = db.query(OntologyVersion).filter(OntologyVersion.id == vid).one()
    draft = svc.derive_version(db, o.ontology_id, notes="测试 draft", created_by=None)
    with pytest.raises(OntologyError):
        build_review(db, draft.id)


def test_review_missing_data_is_review_required(db, risk):
    """缺关键数据的企业进 REVIEW_REQUIRED（待补件），不判安全。"""
    vid, _ = risk
    # 在 draft 上加一个缺 debt_ratio 的企业，发布后生成清单
    from app.ontology.models import Concept

    v = svc.get_version(db, vid)
    draft = svc.derive_version(db, v.ontology_id, notes="加缺数据企业", created_by=None)
    ent_c = db.query(Concept).filter(Concept.version_id == draft.id, Concept.slug == "Enterprise").one()
    svc.create_instance(db, draft.id, {"concept_id": ent_c.id, "name": "缺数据企业", "attributes": {}})
    svc.publish_version(db, draft.id, published_by="test")
    r = build_review(db, draft.id)
    miss = _by_name(r, "缺数据企业")
    assert miss["level"] == "REVIEW_REQUIRED"
    assert "debt_ratio" in miss["missing_attrs"]
    assert not miss["rule_hits"]


# ---------- BR-03：担保敞口 ----------


def test_review_rows_include_guarantee_exposure(db, risk):
    """每行带担保敞口：新能源为精密担保（provides），云岭被精密担保（receives）。"""
    vid, _ = risk
    r = build_review(db, vid)
    solar = _by_name(r, "晨曦新能源有限公司")
    provides = [g for g in solar["guarantee_exposure"] if g["direction"] == "provides"]
    assert any(g["counterparty"] == "晨曦精密制造有限公司" for g in provides)
    assert all(g["evidence"] for g in provides)
    yunling = _by_name(r, "云岭新材料有限公司")
    receives = [g for g in yunling["guarantee_exposure"] if g["direction"] == "receives"]
    assert any(g["counterparty"] == "晨曦精密制造有限公司" for g in receives)


def test_exposure_report_direct_before_indirect(db, risk):
    """传导说明：从云岭出发，直接担保人（精密）标 direct，新能源标 indirect。"""
    vid, idx = risk
    inst = idx["instances"]["云岭新材料有限公司"]
    d = build_exposure_report(db, vid, inst.id)
    impacts = {}
    for p in d["paths"]:
        impacts[p["node"]["name"]] = p["impact"]
    assert impacts.get("晨曦精密制造有限公司") == "direct"
    assert impacts.get("晨曦新能源有限公司") == "indirect"


# ---------- API ----------


def test_review_api(client, db, risk):
    """API 层：GET /api/risk/review/{vid} 返回清单；未发布版本 409。"""
    vid, _ = risk
    resp = client.get(f"/api/risk/review/{vid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["level_counts"]["HIGH"] == 2
    names = [e["name"] for e in body["enterprises"]]
    assert "晨曦新能源有限公司" in names
    # draft 拒绝
    v = svc.get_version(db, vid)
    draft = svc.derive_version(db, v.ontology_id, notes="api 测试", created_by=None)
    resp2 = client.get(f"/api/risk/review/{draft.id}")
    assert resp2.status_code == 409


def test_exposure_api(client, db, risk):
    """API 层：POST /api/risk/exposure 返回传导说明，direct/indirect 标注。"""
    vid, idx = risk
    inst = idx["instances"]["云岭新材料有限公司"]
    resp = client.post("/api/risk/exposure", json={"version_id": vid, "instance_id": inst.id})
    assert resp.status_code == 200
    d = resp.json()
    impacts = {p["node"]["name"]: p["impact"] for p in d["paths"]}
    assert impacts.get("晨曦精密制造有限公司") == "direct"
    assert impacts.get("晨曦新能源有限公司") == "indirect"


# ---------- 审计与传导说明 API（V0.9.2 深化） ----------


def test_audit_api_roundtrip(client, db, risk):
    """POST /api/risk/audit 生成批次 → GET 按 batch_id 查询，四态如实。"""

    vid, _ = risk
    resp = client.post("/api/risk/audit", json={"version_id": vid, "label": "2026Q3"})
    assert resp.status_code == 200
    batch = resp.json()
    assert batch["n_evaluations"] == 18
    resp2 = client.get("/api/risk/audit", params={"batch_id": batch["batch_id"]})
    assert resp2.status_code == 200
    body = resp2.json()
    assert body["n"] == 18
    hit = next(r for r in body["evaluations"] if r["status"] == "hit")
    assert hit["rule_snapshot"]["when"]


def test_exposure_explain_api(client, db, risk):
    """POST /api/risk/exposure/explain 业务语言传导说明：直接担保人带 GR 编号。"""
    vid, idx = risk
    yunling = idx["instances"]["云岭新材料有限公司"]
    resp = client.post(
        "/api/risk/exposure/explain", json={"version_id": vid, "instance_id": yunling.id}
    )
    assert resp.status_code == 200
    d = resp.json()
    assert d["root"] == "云岭新材料有限公司"
    direct = [s for s in d["statements"] if s["impact"] == "direct"]
    assert any("GR-002" in s["text"] and "3,500" in s["text"] for s in direct)


def test_audit_missing_version_404(client, db):
    resp = client.post("/api/risk/audit", json={"version_id": 99999})
    assert resp.status_code == 404
