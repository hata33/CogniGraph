"""示例领域：原型 demo 的 Finance / SupplyChain 移植，应用启动时注册进全局能力图。

如实声明：这是演示/验收领域（与 cognigraph_ontology 原型 README 金额语义一致：
毛利润 350、采购价格影响 +40），让「能力图 / 自然语言入口」开箱可演示。
生产领域不应写在这里：走本体轨（Capability 表）或在部署方显式调用 register_domain。
"""

from dataclasses import dataclass

from .graph import CapabilityGraph, Port
from .registry import register_domain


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


def register_example_domains(graph: CapabilityGraph) -> None:
    register_domain(graph, "Finance", gross_profit)
    register_domain(graph, "SupplyChain", price_effect)


def build_fact(port: Port, values: dict) -> object | None:
    """按端口名构造示例领域的 dataclass fact（NL 数字抽取路径用）。

    非示例领域端口返回 None（调用方如实保留 unbound）。
    """
    mapping = {
        "Accounts": Accounts,
        "Purchases": Purchases,
    }
    cls = mapping.get(port)
    if cls is None:
        return None
    try:
        return cls(**values)
    except TypeError:
        return None


__all__ = [
    "Accounts",
    "Purchases",
    "Evidence",
    "GrossProfit",
    "PriceEffect",
    "gross_profit",
    "price_effect",
    "register_example_domains",
    "build_fact",
]
