"""Hybrid Planner 测试：确定性优先 / LLM 回退（fake gateway）/ 非法 LLM 输出如实 NoPlan。"""

from dataclasses import dataclass

import pytest

from app.capability import CapabilityGraph, CapabilityNode, NoPlan, plan_hybrid
from app.capability.compile_py import register_into


@dataclass(frozen=True)
class Ledger:
    amount: int


class Metric:
    """抽象目标端口：确定性精确匹配下不可达，只能靠子类型（collect / LLM）覆盖。"""


@dataclass(frozen=True)
class Summary(Metric):
    total: int


def make_graph_with_gap():
    """Summary 是 Metric 的子端口；无能力直接产出 Metric 端口。"""

    def summarize(ledger: Ledger) -> Summary:
        return Summary(ledger.amount * 2)

    g = CapabilityGraph()
    register_into(g, "Fin", summarize)
    return g


class FakeChatResult:
    def __init__(self, content: str) -> None:
        self.content = content

    def json(self):
        import json

        return json.loads(self.content)


class FakeGateway:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls = []

    def chat(self, messages, **kw):
        self.calls.append({"messages": messages, **kw})
        return FakeChatResult(self.content)


def test_deterministic_first():
    g = make_graph_with_gap()
    plan = plan_hybrid(g, "Summary", ["Ledger"])
    assert plan.source == "deterministic"
    assert [s.name for s in plan.result.steps] == ["Fin.summarize"]


def test_no_llm_raises_noplan():
    g = make_graph_with_gap()
    with pytest.raises(NoPlan):
        plan_hybrid(g, "Nothing", ["Ledger"], allow_llm=False)


def test_llm_fallback_selects_sequence():
    """goal=抽象端口 Metric：确定性精确匹配 NoPlan，LLM 用子类型产出覆盖目标。"""
    g = make_graph_with_gap()
    gw = FakeGateway('{"steps": ["Fin.summarize"], "reason": "Summary 是 Metric 的子类型"}')
    plan = plan_hybrid(g, "Metric", ["Ledger"], gateway=gw, allow_llm=True)
    assert plan.source == "llm"
    assert plan.llm_steps == ["Fin.summarize"]
    assert plan.llm_reason == "Summary 是 Metric 的子类型"
    assert plan.result.targets == ["Metric"]
    # LLM 收到的清单只含已注册能力
    import json

    prompt = gw.calls[0]["messages"][0]["content"]
    catalog = json.loads(prompt.split("capabilities: ")[1].split("\nfacts:")[0])
    assert {c["name"] for c in catalog} == {"Fin.summarize"}


def test_llm_fallback_executes_end_to_end():
    g = make_graph_with_gap()
    results, trace = g.run("Metric", {"Ledger": Ledger(5)}, collect=True)
    assert results[0].total == 10
    assert trace == ["Fin.summarize"]


def test_llm_unknown_capability_honest_noplan():
    g = make_graph_with_gap()
    gw = FakeGateway('{"steps": ["Fin.summarize", "Ghost.cap"], "reason": "编造"}')
    with pytest.raises(NoPlan):
        plan_hybrid(g, "int", ["Ledger"], gateway=gw, allow_llm=True)


def test_llm_missing_dependency_honest_noplan():
    g = make_graph_with_gap()
    gw = FakeGateway('{"steps": ["Ext.double"], "reason": "跳过依赖"}')
    with pytest.raises(NoPlan):
        plan_hybrid(g, "int", ["Ledger"], gateway=gw, allow_llm=True)


def test_llm_does_not_reach_goal_honest_noplan():
    g = make_graph_with_gap()
    gw = FakeGateway('{"steps": ["Fin.summarize"], "reason": "没到目标"}')
    with pytest.raises(NoPlan):
        plan_hybrid(g, "int", ["Ledger"], gateway=gw, allow_llm=True)


def test_llm_reports_cannot_plan():
    g = make_graph_with_gap()
    gw = FakeGateway('{"steps": [], "reason": "无路径"}')
    with pytest.raises(NoPlan):
        plan_hybrid(g, "int", ["Ledger"], gateway=gw, allow_llm=True)


def test_manual_node_llm_selection():
    """LLM 也可选择手动注册的 steps 节点（本体轨）。"""
    g = CapabilityGraph()
    g.add_port_parent("risk.level", "risk")
    g.register_node(
        CapabilityNode(
            name="ontology.score",
            domain="ontology:score",
            inputs=(("enterprise.profile", "enterprise.profile"),),
            output="risk.level",
            steps=({"id": "c", "uses": "builtin.collect", "with": {"items": ["$input.enterprise.profile"]}},),
        )
    )
    gw = FakeGateway('{"steps": ["ontology.score"], "reason": ""}')
    plan = plan_hybrid(g, "risk", ["enterprise.profile"], gateway=gw, allow_llm=True)
    assert plan.source == "llm"
    assert plan.llm_steps == ["ontology.score"]
