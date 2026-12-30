"""代码轨能力编译器：Python 函数类型签名 → CapabilityNode（原型 register 的移植）。

沿用原型的编译期校验：仅具名参数、必须具体类注解（dataclass/类，不接受 None/泛型）。
类型名成为端口名；__mro__ 自动登记端口继承（子类型 collect 收集依据）。
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import get_type_hints

from .graph import CapabilityGraph, CapabilityNode, Port


@dataclass(frozen=True)
class CompiledCapability:
    node: CapabilityNode
    # 编译期发现的端口继承关系（子端口 → 父端口），调用方负责并入图
    hierarchy: tuple[tuple[Port, Port], ...]


def compile_function(fn: Callable, domain: str) -> CompiledCapability:
    """把一个具名参数、全具体类注解的函数编译为能力节点。"""
    hints = get_type_hints(fn)
    params = inspect.signature(fn).parameters
    if any(
        p.kind not in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY) for p in params.values()
    ):
        raise TypeError(f"{fn.__name__}: only named parameters supported")
    inputs = tuple((k, hints.get(k)) for k in params)
    output = hints.get("return")
    if output is None:
        raise TypeError(f"{fn.__name__}: missing return annotation")
    annotations = [output, *(t for _, t in inputs)]
    if any(type(t) is not type or t is type(None) for t in annotations):
        raise TypeError(f"{fn.__name__}: use concrete class annotations")

    hierarchy = []
    for t in {a for a in annotations if a is not None}:
        for base in t.__mro__[1:]:
            if base.__module__ in ("object", "builtins"):
                break
            hierarchy.append((t.__name__, base.__name__))

    node = CapabilityNode(
        name=f"{domain}.{fn.__name__}",
        domain=domain,
        inputs=tuple((k, t.__name__) for k, t in inputs),
        output=output.__name__,
        handler=fn,
        output_type=output,
    )
    return CompiledCapability(node=node, hierarchy=tuple(hierarchy))


def register_into(graph: CapabilityGraph, domain: str, *handlers: Callable) -> list[CapabilityNode]:
    """把一组函数编译并注册进图（含端口继承），返回节点列表。"""
    nodes = []
    for fn in handlers:
        compiled = compile_function(fn, domain)
        graph.register_node(compiled.node)
        for child, parent in compiled.hierarchy:
            graph.add_port_parent(child, parent)
        nodes.append(compiled.node)
    return nodes
