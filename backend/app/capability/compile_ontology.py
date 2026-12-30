"""本体轨能力编译器：Capability 表行 → CapabilityNode + steps DSL。

端口名取 inputs/outputs 条目的 name 字段（{"name","type","required"} 形态，validator 已约束）。
depends_on_concepts 的 concept 父子关系由 Concept.parent 链并入端口继承表。
本编译器不执行——steps 由 executor.py 在 run() 时解释。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .graph import CapabilityGraph, CapabilityNode, Port


def capabilities_for_version(db: Session, version_id: int) -> list:
    """读取本体版本下全部 Capability 行（经 ontology service 边界，ADR-001）。"""
    from app.ontology.service import capabilities_for_version as _svc_caps

    return _svc_caps(db, version_id)


def _port_names(entries) -> tuple[Port, ...]:
    ports = []
    for e in entries or []:
        name = e.get("name") if isinstance(e, dict) else e
        if isinstance(name, str) and name:
            ports.append(name)
    return tuple(ports)


def compile_capability_row(row) -> CapabilityNode:
    if not row.steps:
        raise ValueError(f"capability {row.slug} has no steps (run validate_version first)")
    ports = _port_names(row.inputs)
    # 本体轨无独立参数名：参数名 = 端口名（$input.<port> 引用同名）
    return CapabilityNode(
        name=f"ontology.{row.slug}",
        domain=f"ontology:{row.slug}",
        inputs=tuple((p, p) for p in ports),
        output=_port_names(row.outputs)[0] if ports or _port_names(row.outputs) else row.slug,
        handler=None,
        steps=tuple(s for s in row.steps if isinstance(s, dict)),
    )


def compile_version(graph: CapabilityGraph, db: Session, version_id: int) -> list[CapabilityNode]:
    """把本体版本的全部 Capability 并入图；depends_on_concepts 的父链进端口继承表。

    概念父链：Concept.parent_id 向上追溯到根，形成 slug 继承（子概念端口是父概念端口的子类型）。
    """
    from app.ontology.models import Concept

    concepts = db.query(Concept).filter(Concept.version_id == version_id).all()
    by_id = {c.id: c for c in concepts}
    for c in concepts:
        parent = c.parent_id
        while parent is not None and parent in by_id:
            graph.add_port_parent(c.slug, by_id[parent].slug)
            parent = by_id[parent].parent_id

    nodes = []
    for row in capabilities_for_version(db, version_id):
        node = compile_capability_row(row)
        graph.register_node(node)
        nodes.append(node)
    return nodes
