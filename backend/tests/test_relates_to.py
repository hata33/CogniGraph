"""跨实例规则（relates_to）验收测试：PRD 制度第十三条。

「已被列为高风险的企业，若其对集团内其他企业的担保余额超过其净资产的 50%，
投资管理部应在专项分析报告中单独披露」（第十五条）；
「高风险企业不得新增对外担保」（第十三条）。

当前规则引擎的 facts 是单实例属性，无法表达"高风险企业 + 存在出站担保关系"
的联合判断。relates_to 条件节点解决它：
- facts 里除本实例属性外，注入关系邻域：{__out__: {guarantees: [对方实例 facts]}}
- relates_to 节点对该邻域求值——命中任一关联实例的条件即算命中
- 语义区分：邻域为空（无担保关系）→ 不命中（缺数据的企业不误伤）
"""

import pytest

from app.ontology.rules import RuleError, RuleSpec, apply_rules, evaluate
from examples.enterprise_risk.scripts.seed_risk_knowledge import seed_risk_knowledge


@pytest.fixture
def risk(db):
    _, vid, idx = seed_risk_knowledge(db)
    return vid, idx


def _rule(when):
    return [
        RuleSpec(
            rule_id=1,
            code="TEST_RELATES",
            name="测试",
            when=when,
            then={"level": "HIGH"},
            priority=10,
            enabled=True,
        )
    ]


def test_relates_to_hits_when_neighbor_satisfies_condition():
    """第十三条：高风险企业存在出站担保 → 违规命中。"""
    facts = {
        "debt_ratio": 0.78,
        "__out__": {"guarantees": [{"name": "晨曦精密制造", "debt_ratio": 0.621}]},
    }
    hits = apply_rules(
        _rule(
            {
                "all": [
                    {"attr": "debt_ratio", "op": ">", "value": 0.75},
                    {
                        "relates_to": {
                            "relation": "guarantees",
                            "as": "g",
                            "where": {"attr": "g.debt_ratio", "op": "exists"},
                        }
                    },
                ]
            }
        ),
        facts,
    )
    assert len(hits) == 1
    assert "debt_ratio > 0.75" in hits[0].matched


def test_relates_to_not_hit_when_no_relation():
    """高风险但无出站担保 → 第十三条不命中（邻域空 ≠ 缺数据，不误伤）。"""
    facts = {"debt_ratio": 0.78, "__out__": {}}
    hits = apply_rules(
        _rule({"relates_to": {"relation": "guarantees", "as": "g", "where": {"attr": "g.name", "op": "exists"}}}),
        facts,
    )
    assert hits == []


def test_relates_to_not_hit_when_neighbor_fails_condition():
    """有担保关系但对方不满足条件 → 不命中。"""
    facts = {"__out__": {"guarantees": [{"name": "X"}]}}
    hits = apply_rules(
        _rule(
            {"relates_to": {"relation": "guarantees", "as": "g",
             "where": {"attr": "g.debt_ratio", "op": ">", "value": 0.9}}}
        ),
        facts,
    )
    assert hits == []


def test_relates_to_missing_relation_is_not_error():
    """邻域里根本没有该 relation 键 → 视为空邻域（不命中），不是 RuleError。"""
    hits = apply_rules(
        _rule({"relates_to": {"relation": "owns", "as": "o", "where": {"attr": "o.name", "op": "exists"}}}),
        {"__out__": {"guarantees": []}},
    )
    assert hits == []


def test_relates_to_direction_in():
    """入站关系方向：被担保方邻域（__in__）。"""
    facts = {
        "__in__": {"risk_exposure_to": [{"name": "晨曦精密制造", "debt_ratio": 0.621}]},
    }
    hits = apply_rules(
        _rule(
            {"relates_to": {"relation": "risk_exposure_to", "direction": "in", "as": "g",
             "where": {"attr": "g.name", "op": "exists"}}}
        ),
        facts,
    )
    assert len(hits) == 1


def test_relates_to_neighbor_attrs_missing_is_honest():
    """邻域实例缺属性 → 该邻居的条件不命中（缺数据 ≠ 满足），其他邻居不受影响。"""
    facts = {
        "__out__": {
            "guarantees": [
                {"name": "无数据企业"},  # 缺 debt_ratio
                {"name": "有数据", "debt_ratio": 0.9},
            ]
        },
    }
    hits = apply_rules(
        _rule(
            {"relates_to": {"relation": "guarantees", "as": "g",
             "where": {"attr": "g.debt_ratio", "op": ">", "value": 0.8}}}
        ),
        facts,
    )
    assert len(hits) == 1  # 第二个邻居命中


def test_relates_to_shape_validation():
    """relates_to 节点结构校验：缺 relation / as → RuleError。"""
    with pytest.raises(RuleError):
        evaluate({"relates_to": {"where": {"attr": "g.name", "op": "exists"}}}, {"__out__": {}})
    with pytest.raises(RuleError):
        evaluate(
            {"relates_to": {"relation": "guarantees", "where": {"attr": "g.name", "op": "exists"}}},
            {"__out__": {}},
        )


# ---------- 与 seed 数据的集成：第十三条端到端 ----------


def test_article_13_on_seeded_data(db, risk):
    """seed 数据端到端：新能源（HIGH，78%）有出站担保 GR-001 → 第十三条违规命中；
    生物医药（WATCH）有入站担保但无出站 → 不命中。"""
    from app.ontology.rules import RuleSpec

    vid, idx = risk
    # 手动给新能源构造 __out__ 邻域（服务层会注入，这里直接测规则层）
    precision_facts = {**idx["instances"]["晨曦精密制造有限公司"].attributes, "name": "晨曦精密制造"}
    solar_facts = {
        **idx["instances"]["晨曦新能源有限公司"].attributes,
        "__out__": {"guarantees": [precision_facts]},
    }
    rules = [
        RuleSpec(
            rule_id=1,
            code="POLICY_ARTICLE_13",
            name="高风险企业不得新增对外担保",
            when={
                "all": [
                    {"attr": "debt_ratio", "op": ">", "value": 0.75},
                    {"relates_to": {"relation": "guarantees", "as": "g", "where": {"attr": "g.name", "op": "exists"}}},
                ]
            },
            then={"level": "HIGH", "action": "BLOCK_NEW_GUARANTEE", "message": "第十三条：高风险企业不得新增对外担保"},
            priority=5,
        )
    ]
    hits = apply_rules(rules, solar_facts)
    assert any(h.code == "POLICY_ARTICLE_13" for h in hits)
    # 生物医药没有 __out__ 担保 → 不命中
    bio_facts = {**idx["instances"]["晨曦生物医药有限公司"].attributes, "__out__": {}}
    assert apply_rules(rules, bio_facts) == []
