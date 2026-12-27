"""PRD 首期业务验收案例的回归测试（BR-02 / BR-03 / BR-04）。

依据 docs/09-prd.md「首期业务验收案例」：用 seed_risk_knowledge 脚本把虚构
制度条款、财报数值与担保台账编码为本体规则与实例，然后验证业务人员应能
核实的每个结果。全部确定性计算，不走 LLM。

红灯先行：本文件先于 seed 实现编写。
"""

import pytest

from app.ontology import service as svc
from app.ontology.propagation import propagate
from examples.enterprise_risk.scripts.seed_risk_knowledge import seed_risk_knowledge


@pytest.fixture
def risk(db):
    """seed 后返回 (ontology, version_id, 实例与规则的索引字典)。"""
    return seed_risk_knowledge(db)


# ---------- BR-02：风险识别与分级 ----------


def test_solar_debt_ratio_78_triggers_high_risk(db, risk):
    """验收案例 1：晨曦新能源 78.0% > 75% 预警线 → 列为高风险，附第五条依据。"""
    _, vid, idx = risk
    solar = idx["instances"]["晨曦新能源有限公司"]
    hits = svc.apply_rules_for_version(db, vid, dict(solar.attributes))
    codes = [h.code for h in hits]
    assert "FINANCIAL_RISK_HIGH_DEBT" in codes
    hit = next(h for h in hits if h.code == "FINANCIAL_RISK_HIGH_DEBT")
    assert hit.level == "HIGH"
    assert hit.facts_used["debt_ratio"] == 0.78
    # 依据可核查：命中信息带制度条款出处
    assert "第五条" in (hit.message or "") or "第五条" in str(hit.then)


def test_yunling_784_triggers_high_risk(db, risk):
    """验收案例 1：云岭新材料 78.4% 同样触发高风险。"""
    _, vid, idx = risk
    yunling = idx["instances"]["云岭新材料有限公司"]
    hits = svc.apply_rules_for_version(db, vid, dict(yunling.attributes))
    assert any(h.code == "FINANCIAL_RISK_HIGH_DEBT" for h in hits)


def test_biopharm_664_is_watch_not_high(db, risk):
    """验收案例 2：晨曦生物医药 66.4% 落入 65%-75% 区间 → 重点关注，不触发高风险。"""
    _, vid, idx = risk
    bio = idx["instances"]["晨曦生物医药有限公司"]
    hits = svc.apply_rules_for_version(db, vid, dict(bio.attributes))
    codes = [h.code for h in hits]
    assert "FINANCIAL_RISK_WATCH" in codes
    assert "FINANCIAL_RISK_HIGH_DEBT" not in codes
    watch = next(h for h in hits if h.code == "FINANCIAL_RISK_WATCH")
    assert watch.level == "MEDIUM"


def test_leasing_industry_exception_requires_review(db, risk):
    """验收案例 2：晨曦融资租赁 81.0% 超线但按金融行业口径需人工核实，
    不得直接判为高风险——行业例外必须显式暴露，不能静默放过。"""
    _, vid, idx = risk
    leasing = idx["instances"]["晨曦融资租赁有限公司"]
    hits = svc.apply_rules_for_version(db, vid, dict(leasing.attributes))
    codes = [h.code for h in hits]
    # 不命中一般高风险规则（scope 排除金融业）
    assert "FINANCIAL_RISK_HIGH_DEBT" not in codes
    # 但必须命中行业例外复核提示
    assert "FINANCIAL_RISK_INDUSTRY_EXCEPTION" in codes
    exc = next(h for h in hits if h.code == "FINANCIAL_RISK_INDUSTRY_EXCEPTION")
    assert exc.level == "MEDIUM"
    assert "复核" in (exc.message or "")


def test_missing_data_is_not_safe(db, risk):
    """BR-04 底线：缺少证据不得判定安全。缺负债率的企业不触发高风险，
    但 missing_attrs 必须暴露「无法判断」而不是静默通过。"""
    _, vid, idx = risk
    hits = svc.apply_rules_for_version(db, vid, {"name": "缺数据企业"})
    assert not any(h.code == "FINANCIAL_RISK_HIGH_DEBT" for h in hits)
    # 用单规则诊断拿到缺失清单
    rule_map = {r.code: r for r in svc.rule_specs_for_version(db, vid)}
    diag = svc.evaluate_rule(db, rule_map["FINANCIAL_RISK_HIGH_DEBT"].rule_id, {"name": "缺数据企业"})
    assert diag["hit"] is False
    assert "debt_ratio" in diag["missing_attrs"]


# ---------- BR-03：担保传导 ----------


def test_guarantee_chain_two_hop_direction(db, risk):
    """验收案例 3：GR-001+GR-002 还原 新能源→精密→云岭 的两跳担保链。
    云岭违约时首先涉及的是晨曦精密制造（直接担保人），不是新能源（间接）。"""
    _, vid, idx = risk
    insts = idx["instances"]
    relations = idx["guarantee_relations"]
    # 关系方向不得颠倒：GR-001 source=新能源 target=精密
    gr1 = next(r for r in relations if r["record"] == "GR-001")
    assert gr1["source"] == "晨曦新能源有限公司" and gr1["target"] == "晨曦精密制造有限公司"
    gr2 = next(r for r in relations if r["record"] == "GR-002")
    assert gr2["source"] == "晨曦精密制造有限公司" and gr2["target"] == "云岭新材料有限公司"
    assert insts["晨曦新能源有限公司"].attributes["debt_ratio"] == 0.78


def test_guarantee_propagation_from_yunling(db, risk):
    """从云岭出发沿担保反查：直接担保人精密制造先暴露，新能源为间接影响。
    传导引擎 include_kinds 需包含担保关系类型。"""
    _, vid, idx = risk
    yunling = idx["instances"]["云岭新材料有限公司"]
    report = propagate(db, vid, yunling.id, include_kinds=("causal_hypothesis", "dependency", "guarantee"))
    names_in_paths = {n.name for p in report.paths for n in p.path}
    assert "晨曦精密制造有限公司" in names_in_paths  # 直接担保人
    # 深度 1 的节点是直接担保人；新能源是深度 2 的间接影响
    depth1 = {n.name for p in report.paths if len(p.path) == 2 for n in [p.node]}
    assert "晨曦精密制造有限公司" in depth1


def test_guarantee_relations_carry_evidence(db, risk):
    """BR-04：每条担保关系必须可追溯到台账记录。"""
    _, vid, idx = risk
    for r in idx["guarantee_relations"]:
        assert r["evidence"], f"担保关系 {r['record']} 缺少证据"


# ---------- BR-02 附加：期限与待办 ----------


def test_high_risk_rule_carries_deadline_action(db, risk):
    """验收案例 5：高风险触发时，建议动作必须携带第七条 10 个工作日期限依据，
    但只是系统建议，不是自动处置。"""
    _, vid, idx = risk
    solar = idx["instances"]["晨曦新能源有限公司"]
    hits = svc.apply_rules_for_version(db, vid, dict(solar.attributes))
    hit = next(h for h in hits if h.code == "FINANCIAL_RISK_HIGH_DEBT")
    action = hit.then
    assert action.get("action") == "SPECIAL_ANALYSIS_REQUIRED"
    assert action.get("deadline_workdays") == 10
    assert "第七条" in str(action.get("basis") or hit.message or "")


# ---------- seed 幂等与隔离 ----------


def test_seed_is_idempotent(db, risk):
    """重复 seed：每次写入同一套实例/关系/规则，不产生重复数据。
    版本会演进（发布旧版→派生新版），但新版本内的实例集合与首次一致。"""
    from app.ontology.models import OntologyInstance

    _, vid1, idx1 = risk
    _, vid2, idx2 = seed_risk_knowledge(db)
    n = len(idx1["instances"])
    assert len(idx2["instances"]) == n
    _, vid3, _ = seed_risk_knowledge(db)
    total = db.query(OntologyInstance).filter(OntologyInstance.version_id == vid3).count()
    assert total == n
    # 每个企业恰一个实例（不因重跑翻倍）
    for name in idx1["instances"]:
        cnt = (
            db.query(OntologyInstance)
            .filter(OntologyInstance.version_id == vid3, OntologyInstance.name == name)
            .count()
        )
        assert cnt == 1, f"{name} 在新版本中出现 {cnt} 次"


def test_version_is_published_after_seed(db, risk):
    """seed 完成后版本应为 published 状态：业务规则可执行、结构已定。"""
    _, vid, _ = risk
    v = svc.get_version(db, vid)
    assert v.status == "published"
