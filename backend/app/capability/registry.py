"""Agent Registry：双轨能力合并快照。

代码轨（compile_py 注册的全局图）+ 本体轨（Capability 表编译）汇入同一张 CapabilityGraph。
重名冲突时本体轨优先，冲突如实记录（诚实原则：不静默覆盖）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from .compile_ontology import compile_version
from .graph import CapabilityGraph, CapabilityNode

# 代码轨全局注册表：进程内共享（原型 Runtime.agents 的多领域形态）。
# 领域注册一次即常驻；测试用 build_graph() 建独立图。
_GLOBAL = CapabilityGraph()


def global_graph() -> CapabilityGraph:
    return _GLOBAL


def register_domain(graph: CapabilityGraph, domain: str, *handlers) -> list[CapabilityNode]:
    from .compile_py import register_into

    return register_into(graph, domain, *handlers)


@dataclass
class Snapshot:
    graph: CapabilityGraph
    # 合并冲突：能力名 → 被覆盖的代码轨能力名列表
    conflicts: list[str] = field(default_factory=list)
    ontology_version_id: int | None = None


def build_snapshot(
    db: Session | None,
    ontology_version_id: int | None,
    *,
    base: CapabilityGraph | None = None,
) -> Snapshot:
    """合并快照：代码轨为底，本体轨叠加（重名本体轨优先，冲突记录）。

    db/ontology_version_id 任一为空则只有代码轨。
    """
    conflicts: list[str] = []
    if base is not None:
        graph = base
    else:
        # 深拷贝语义：新建图并重放全局注册（CapabilityNode frozen dataclass，共享安全）
        graph = CapabilityGraph()
        for node in _GLOBAL.nodes:
            graph.register_node(node)
        # 端口继承表也重放
        for child, parents in _GLOBAL.parents.items():
            for p in parents:
                graph.add_port_parent(child, p)

    if db is not None and ontology_version_id is not None:
        from .compile_ontology import capabilities_for_version

        for row in capabilities_for_version(db, ontology_version_id):
            name = f"ontology.{row.slug}"
            # 本体轨能力名以 ontology. 前缀命名；与代码轨 domain.name 命名空间天然隔离，
            # 仅当 capability 全名与现有节点相同时才构成冲突（罕见，如实记录，本体轨优先）
            if graph.node(name) is not None:
                conflicts.append(name)
                graph.remove_node(name)
        compile_version(graph, db, ontology_version_id)

    return Snapshot(graph=graph, conflicts=conflicts, ontology_version_id=ontology_version_id)
