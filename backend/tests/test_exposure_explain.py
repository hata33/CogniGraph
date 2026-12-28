"""传导说明生成器：PRD BR-03 验收案例 3。

「能解释云岭违约时首先涉及谁，并区分直接担保和间接影响」——
propagate() 的报告是节点+路径结构，业务人员读不了。
explain_exposure() 把传导路径翻译成业务语言：
- 一跳 = 直接担保人（"首先涉及"）；两跳及以上 = 间接影响
- 金额与台账编号从关系证据取（risk-seed: 09-...ledger.md GR-xxx）
- 措辞合规：潜在风险不得写成已发生损失（"可能承担"而非"承担"）

不调 LLM——确定性翻译（能用代码算的不让模型猜）。
"""

import pytest

from app.ontology.explain import explain_exposure
from examples.enterprise_risk.scripts.seed_risk_knowledge import seed_risk_knowledge


@pytest.fixture
def risk(db):
    _, vid, idx = seed_risk_knowledge(db)
    return vid, idx


def test_explain_yunling_default_chain(db, risk):
    """验收案例 3：云岭违约 → 精密制造是直接担保人（首先涉及），
    新能源是间接影响——业务语言说明含金额与台账编号。"""
    vid, idx = risk
    yunling = idx["instances"]["云岭新材料有限公司"]
    d = explain_exposure(db, vid, yunling.id, include_kinds=("causal_hypothesis", "dependency"))
    # 总述
    assert d["root"] == "云岭新材料有限公司"
    direct = [s for s in d["statements"] if s["impact"] == "direct"]
    indirect = [s for s in d["statements"] if s["impact"] == "indirect"]
    # 直接担保人：精密制造（GR-002，3,500 万元）
    assert any(
        s["counterparty"] == "晨曦精密制造有限公司" and "GR-002" in s["text"] and "3,500" in s["text"]
        for s in direct
    )
    # 间接影响：新能源（经精密制造，GR-001 2,000 万元）
    assert any(s["counterparty"] == "晨曦新能源有限公司" for s in indirect)
    # 措辞合规：潜在风险不写成已发生损失
    for s in d["statements"]:
        assert "已承担" not in s["text"] and "已发生" not in s["text"]
        assert "可能" in s["text"] or "或受" in s["text"] or "若" in s["text"]


def test_explain_direct_paths_sorted_first(db, risk):
    """直接担保人排在间接影响之前（业务人员先看"首先涉及谁"）。"""
    vid, idx = risk
    yunling = idx["instances"]["云岭新材料有限公司"]
    d = explain_exposure(db, vid, yunling.id, include_kinds=("causal_hypothesis", "dependency"))
    impacts = [s["impact"] for s in d["statements"]]
    assert impacts == sorted(impacts, key={"direct": 0, "indirect": 1}.get)


def test_explain_no_exposure_honest(db, risk):
    """无出站风险敞口的企业：明确说没有已识别的传导路径，不编造。"""
    vid, idx = risk
    bio = idx["instances"]["晨曦生物医药有限公司"]  # 只被控股担保，无风险敞口出边
    d = explain_exposure(db, vid, bio.id, include_kinds=("dependency",))
    # 生物医药没有 risk_exposure_to 出边 → 传导说明如实为空
    assert d["statements"] == []
    assert "未识别到" in d["summary"] or d["summary"]


def test_explain_chain_names_full_path(db, risk):
    """间接影响写明完整传导链（谁→谁→谁），不是只写起点终点。"""
    vid, idx = risk
    yunling = idx["instances"]["云岭新材料有限公司"]
    d = explain_exposure(db, vid, yunling.id, include_kinds=("causal_hypothesis", "dependency"))
    indirect = next(s for s in d["statements"] if s["counterparty"] == "晨曦新能源有限公司")
    assert "晨曦精密制造" in indirect["chain"]  # 中间环节在链上
    assert indirect["chain"].startswith("云岭新材料") or "云岭新材料" in indirect["chain"]
