"""规则引擎：确定性条件评估。"""

import pytest

from app.ontology.rules import RuleError, RuleSpec, apply_rules, evaluate, evaluate_single, in_scope, missing_attrs


def spec(code="R1", when=None, then=None, **kw):
    return RuleSpec(rule_id=1, code=code, name=code, when=when or {}, then=then or {"level": "HIGH"}, **kw)


FACTS = {"debt_ratio": 0.78, "revenue_yoy": -0.2, "net_profit": 300, "industry": "制造业", "nested": {"a": {"b": 5}}}


@pytest.mark.parametrize(
    "node, expected",
    [
        ({"attr": "debt_ratio", "op": ">", "value": 0.75}, True),
        ({"attr": "debt_ratio", "op": ">", "value": 0.8}, False),
        ({"attr": "debt_ratio", "op": ">=", "value": 0.78}, True),
        ({"attr": "debt_ratio", "op": "<", "value": 0.75}, False),
        ({"attr": "debt_ratio", "op": "<=", "value": 0.78}, True),
        ({"attr": "industry", "op": "==", "value": "制造业"}, True),
        ({"attr": "industry", "op": "!=", "value": "制造业"}, False),
        ({"attr": "industry", "op": "in", "value": ["制造业", "建筑业"]}, True),
        ({"attr": "industry", "op": "not_in", "value": ["制造业"]}, False),
        ({"attr": "debt_ratio", "op": "between", "value": [0.7, 0.8]}, True),
        ({"attr": "debt_ratio", "op": "between", "value": [0.1, 0.5]}, False),
        ({"attr": "nested.a.b", "op": "==", "value": 5}, True),
        ({"attr": "not_exist", "op": "exists"}, False),
        ({"attr": "debt_ratio", "op": "exists"}, True),
        ({"attr": "not_exist", "op": "missing"}, True),
        ({"attr": "name", "op": "contains", "value": "有限"}, False),  # 不存在的字段 contains 为 False
    ],
)
def test_leaf_operators(node, expected):
    assert evaluate(node, FACTS) is expected


def test_missing_attr_does_not_hit():
    """数据缺失 → 条件为 False。不能把「没有数据」当成「触发」或「未触发」。"""
    assert evaluate({"attr": "unknown", "op": ">", "value": 0}, FACTS) is False
    assert evaluate({"attr": "unknown", "op": "<", "value": 0}, FACTS) is False


def test_groups():
    cond = {
        "all": [
            {"attr": "debt_ratio", "op": ">", "value": 0.75},
            {
                "any": [
                    {"attr": "revenue_yoy", "op": "<", "value": -0.1},
                    {"attr": "net_profit", "op": "<", "value": 100},
                ]
            },
            {"not": {"attr": "industry", "op": "==", "value": "金融业"}},
        ]
    }
    trace = []
    assert evaluate(cond, FACTS, trace=trace) is True
    assert trace == ["debt_ratio > 0.75", "revenue_yoy < -0.1"]


def test_not_group_hides_trace():
    trace = []
    evaluate({"not": {"attr": "industry", "op": "==", "value": "x"}}, FACTS, trace=trace)
    assert trace == []


def test_malformed_raises():
    with pytest.raises(RuleError):
        evaluate({"attr": "x"}, FACTS)
    with pytest.raises(RuleError):
        evaluate("not a dict", FACTS)
    with pytest.raises(RuleError):
        evaluate({"attr": "x", "op": "regex", "value": "1"}, FACTS)


def test_incompatible_types_are_false_not_error():
    assert evaluate({"attr": "industry", "op": ">", "value": 1}, FACTS) is False


def test_missing_attrs_report():
    cond = {
        "all": [
            {"attr": "debt_ratio", "op": ">", "value": 0.7},
            {"attr": "nope", "op": ">", "value": 1},
            {"attr": "also_nope", "op": "exists"},
        ]
    }
    assert missing_attrs(cond, FACTS) == ["nope"]


def test_in_scope():
    assert in_scope({}, FACTS)
    assert in_scope({"industry": "制造业"}, FACTS)
    assert in_scope({"industry": ["制造业", "建筑业"]}, FACTS)
    assert not in_scope({"industry": "金融业"}, FACTS)
    assert not in_scope({"industry": ["a", "b"]}, FACTS)


def test_apply_rules_sorted_by_priority_and_level():
    rules = [
        spec("LOW_P", {"attr": "debt_ratio", "op": ">", "value": 0}, {"level": "MEDIUM"}, priority=200),
        spec("HIGH_P", {"attr": "debt_ratio", "op": ">", "value": 0}, {"level": "CRITICAL"}, priority=10),
        spec(
            "OUT_OF_SCOPE",
            {"attr": "debt_ratio", "op": ">", "value": 0},
            {"level": "HIGH"},
            scope={"industry": "金融业"},
        ),
        spec("DISABLED", {"attr": "debt_ratio", "op": ">", "value": 0}, enabled=False),
        spec("NOT_HIT", {"attr": "debt_ratio", "op": "<", "value": 0}),
    ]
    hits = apply_rules(rules, FACTS)
    assert [h.code for h in hits] == ["HIGH_P", "LOW_P"]
    assert hits[0].facts_used == {"debt_ratio": 0.78}
    assert hits[0].matched == ["debt_ratio > 0"]


def test_evaluate_single_diagnoses():
    r = spec("R", {"all": [{"attr": "debt_ratio", "op": ">", "value": 0.9}, {"attr": "nope", "op": ">", "value": 0}]})
    d = evaluate_single(r, FACTS)
    assert d["hit"] is False
    assert d["missing_attrs"] == ["nope"]
    assert d["in_scope"] is True
    assert d["then"] is None
