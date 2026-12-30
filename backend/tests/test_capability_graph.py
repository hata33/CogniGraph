"""能力图内核测试：cognigraph_ontology 原型 6 用例的移植 + 端口字符串语义等价用例。

原型行为锁定：前向可达 / 反向裁剪 / 注册序决胜 / 每端口一值 / NoPlan / 输出类型校验。
"""

from dataclasses import dataclass

import pytest

from app.capability import CapabilityGraph, CapabilityNode, NoPlan


@dataclass(frozen=True)
class Accounts:
    revenue: int
    cost: int


@dataclass(frozen=True)
class Purchases:
    prior_price: int
    current_price: int
    quantity: int


@dataclass(frozen=True)
class Evidence:
    amount: int


class GrossProfit(Evidence):
    pass


class PriceEffect(Evidence):
    pass


def gross_profit(data: Accounts) -> GrossProfit:
    return GrossProfit(data.revenue - data.cost)


def price_effect(data: Purchases) -> PriceEffect:
    return PriceEffect((data.current_price - data.prior_price) * data.quantity)


def make_graph(*domains: tuple[str, tuple]) -> CapabilityGraph:
    from app.capability import register_into

    g = CapabilityGraph()
    for domain, handlers in domains:
        register_into(g, domain, *handlers)
    return g


# ---- 原型 test_extension 的移植 ----


def test_extension():
    g = make_graph(("Finance", (gross_profit,)))
    facts = {"Accounts": Accounts(1000, 650), "Purchases": Purchases(10, 12, 20)}
    results, trace = g.run("Evidence", facts, collect=True)
    assert [r.amount for r in results] == [350]
    g = make_graph(("Finance", (gross_profit,)))
    from app.capability import register_into

    register_into(g, "SupplyChain", price_effect)
    results, trace = g.run("Evidence", facts, collect=True)
    assert sorted(r.amount for r in results) == [40, 350]
    # 缺 Purchases 时供应链分支跳过，财务分支照常
    results, _ = g.run("Evidence", {"Accounts": Accounts(1000, 650)}, collect=True)
    assert [r.amount for r in results] == [350]


# ---- 原型 test_chain_and_pruning 的移植 ----


def test_chain_and_pruning():
    def report(value: GrossProfit, label: str) -> bytes:
        return (label + str(value.amount)).encode()

    g = CapabilityGraph()
    from app.capability import register_into

    register_into(g, "Finance", gross_profit)
    register_into(g, "Report", report)
    register_into(g, "Supply", price_effect)
    results, trace = g.run("bytes", {"Accounts": Accounts(1000, 650), "str": "A", "Purchases": Purchases(1, 2, 3)})
    assert results == [b"A350"]
    assert trace == ["Finance.gross_profit", "Report.report"]


# ---- 原型 test_cycle 的移植 ----


def test_cycle():
    def a(x: int) -> str:
        return str(x)

    def b(x: str) -> int:
        return int(x)

    g = make_graph(("Loop", (a, b)))
    with pytest.raises(NoPlan):
        g.run("str", {})


# ---- 原型 test_output 的移植 ----


def test_output_type_validation():
    def bad() -> int:
        return "oops"

    g = make_graph(("Bad", (bad,)))
    with pytest.raises(TypeError):
        g.run("int", {})


# ---- 原型 test_duplicate 的移植 ----


def test_duplicate():
    g = CapabilityGraph()
    from app.capability import register_into

    register_into(g, "Finance", gross_profit)
    with pytest.raises(ValueError):
        register_into(g, "Finance", gross_profit)


# ---- 原型 test_missing 的移植 ----


def test_missing():
    g = make_graph(("Finance", (gross_profit,)))
    with pytest.raises(NoPlan):
        g.run("GrossProfit", {})


# ---- 端口字符串语义（内核泛化的直接用例，不依赖 Python 类型） ----


def test_string_ports_and_manual_registration():
    g = CapabilityGraph()
    g.register_node(
        CapabilityNode(
            name="ontology.solvency",
            domain="ontology:solvency",
            inputs=(("enterprise.profile", "enterprise.profile"),),
            output="enterprise.risk_level",
            steps=({"id": "calc", "uses": "builtin.project"},),
        )
    )
    plan = g.plan("enterprise.risk_level", ["enterprise.profile"])
    assert [n.name for n in plan.steps] == ["ontology.solvency"]
    assert plan.pruned == []

    # 不可达
    with pytest.raises(NoPlan):
        g.plan("enterprise.risk_level", [])


def test_port_hierarchy_collect():
    g = CapabilityGraph()
    g.add_port_parent("risk.level.high", "risk.level")
    g.add_port_parent("risk.level.low", "risk.level")
    g.register_node(
        CapabilityNode(name="d1", domain="D", inputs=(("x", "x"),), output="risk.level.high", handler=lambda x: "high")
    )
    g.register_node(
        CapabilityNode(name="d2", domain="D", inputs=(("x", "x"),), output="risk.level.low", handler=lambda x: "low")
    )
    g.register_node(
        CapabilityNode(name="d3", domain="D", inputs=(("x", "x"),), output="risk.other", handler=lambda x: "x")
    )
    results, trace = g.run("risk.level", {"x": 1}, collect=True)
    assert sorted(results) == ["high", "low"]
    assert set(trace) == {"d1", "d2"}


def test_fact_port_shadows_producer():
    """初始 facts 提供的端口不让同端口生产者重复执行（原型行为）。"""
    calls = []

    def produce() -> int:
        calls.append(1)
        return 1

    def stringify(x: int) -> str:
        return str(x)

    g = CapabilityGraph()
    from app.capability import register_into

    register_into(g, "P", produce, stringify)
    results, trace = g.run("str", {"int": 1})
    assert results == ["1"]
    assert trace == ["P.stringify"]
    assert calls == []  # int 已由 facts 提供，produce 不重复执行
