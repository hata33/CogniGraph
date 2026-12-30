"""能力图内核：cognigraph_ontology 原型（core.py）的语义移植。

与原型的唯一语义差异：端口从 Python type 对象泛化为命名端口字符串（Port）。
原型行为原样保留（前向可达 / 反向裁剪 / 注册序决胜 / 每端口一值 / NoPlan）——
backend/tests/test_capability_graph.py 移植了原型全部用例锁定行为。

原型来源：用户云端会话产物（2026-12-29），本模块为其在 CogniGraph 架构内的落地。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

Port = str


class NoPlan(ValueError):
    """目标端口不可达：缺输入或存在循环。与原型 NoPlan 同名同义。"""


@dataclass(frozen=True)
class CapabilityNode:
    """能力节点：命名输入端口 → 单一输出端口。

    handler 与 steps 二选一（或都为空 = 仅参与规划，如本体轨尚未执行的节点）：
    - handler 不为空：代码轨，run() 直接调用
    - steps 不为空：本体轨 steps DSL，run() 由 executor 解释执行
    """

    name: str
    domain: str
    # (参数名, 输入端口) 对：plan 按端口推导，run 按参数名绑定 handler 实参（原型 (k, type) 形态）
    inputs: tuple[tuple[str, Port], ...]
    output: Port
    handler: Callable | None = None
    steps: tuple[dict, ...] | None = None
    # 代码轨：输出值的 Python 类型（用于类型校验）；本体轨为 None 跳过类型校验
    output_type: type | None = None


@dataclass
class PlanResult:
    """plan() 的完整结果：供 API 干跑与 Hybrid Planner 标注来源。"""

    steps: list[CapabilityNode] = field(default_factory=list)
    targets: list[Port] = field(default_factory=list)
    # 确定性规划下未参与执行的被裁剪节点（诚实展示：跳过 ≠ 失败）
    pruned: list[str] = field(default_factory=list)


class CapabilityGraph:
    """能力图：跨领域的无序能力集合 + 类型前向推导规划器。

    语义（与原型一致）：
    - 每个输出端口最多一个生产者；先注册者胜（注册序决胜）
    - plan：从已知端口前向推导所有可达能力，再反向只保留目标依赖闭包
    - collect=True：目标为已知端口中所有 goal 的子端口（经端口继承表），缺输入的分支跳过
    - run：每端口一个 fact 值；代码轨校验 handler 输出的 Python 类型
    """

    def __init__(self) -> None:
        self._nodes: dict[str, CapabilityNode] = {}  # name → node
        # 输出端口 → 生产者节点（先注册者保留）
        self._producers: dict[Port, CapabilityNode] = {}
        # 端口继承表：子端口 → 直接父端口集合（代码轨来自 __mro__，本体轨来自 concept parent）
        self._parents: dict[Port, set[Port]] = {}

    # ---- 注册 ----

    def register_node(self, node: CapabilityNode) -> None:
        if not node.domain:
            raise ValueError(f"empty domain for {node.name}")
        if node.name in self._nodes:
            raise ValueError(f"duplicate capability: {node.name}")
        if node.handler is None and node.steps is None:
            raise ValueError(f"capability {node.name} has neither handler nor steps")
        # 与原型一致：先注册的生产者保留；重复输出静默忽略后来者（plan 仍可达，仅不重复生产）
        self._nodes[node.name] = node
        self._producers.setdefault(node.output, node)

    def add_port_parent(self, child: Port, parent: Port) -> None:
        """登记端口继承（collect 模式的子类型收集依据）。"""
        if child == parent:
            return
        self._parents.setdefault(child, set()).add(parent)

    def has_port(self, port: Port) -> bool:
        return port in self._producers

    @property
    def nodes(self) -> list[CapabilityNode]:
        return list(self._nodes.values())

    def node(self, name: str) -> CapabilityNode | None:
        return self._nodes.get(name)

    def producer_of(self, port: Port) -> CapabilityNode | None:
        return self._producers.get(port)

    @property
    def parents(self) -> dict[Port, set[Port]]:
        """端口继承表（只读视图）。"""
        return self._parents

    def remove_node(self, name: str) -> None:
        """移除节点；若它是某端口的注册生产者，该端口回退为无生产者。"""
        node = self._nodes.pop(name, None)
        if node is not None and self._producers.get(node.output) is node:
            del self._producers[node.output]

    # ---- 规划（原型 plan 的移植） ----

    def can_produce(self, port: Port) -> bool:
        """端口是否可被产出：有生产者，或是某节点的可推导中间端口（有子端口能产出它）。"""
        if port in self._producers:
            return True
        # 有已知子端口的抽象端口视为可产出（collect 模式可收集）
        return any(self._is_subtype(child, port) for child in self._producers)

    def candidate_ports(self) -> list[Port]:
        return sorted(self._producers)

    def missing_inputs(self, goal: Port, known: Iterable[Port]) -> list[Port]:
        """goal 生产链上缺失且无生产者的输入端口（NL resolve 的 unbound 计算与补参提示）。"""
        known_set = set(known)
        missing: set[Port] = set()
        visited: set[Port] = set()
        stack = [goal]
        while stack:
            p = stack.pop()
            if p in visited or p in known_set:
                continue
            visited.add(p)
            producer = self._producers.get(p)
            if producer is None:
                # 无直接生产者：能经子类型产出（有节点的输出是该端口的子端口）则沿子类型继续；
                # 也没有可用的已知子端口 → 真正的缺口
                subtype_outputs = [out for out in self._producers if self._is_subtype(out, p)]
                if subtype_outputs:
                    stack.extend(subtype_outputs)
                elif not any(self._is_subtype(child, p) for child in known_set):
                    missing.add(p)
                continue
            for _, port in producer.inputs:
                if port not in known_set:
                    stack.append(port)
        return sorted(missing)

    def is_subtype(self, port: Port, ancestor: Port) -> bool:
        """端口继承判断（collect 模式的子类型收集）。"""
        return self._is_subtype(port, ancestor)

    def _is_subtype(self, port: Port, ancestor: Port) -> bool:
        if port == ancestor:
            return True
        stack, seen = list(self._parents.get(port, ())), set()
        while stack:
            p = stack.pop()
            if p == ancestor:
                return True
            if p in seen:
                continue
            seen.add(p)
            stack.extend(self._parents.get(p, ()))
        return False

    def plan(
        self,
        goal: Port,
        facts: Iterable[Port],
        *,
        collect: bool = False,
    ) -> PlanResult:
        known: set[Port] = set(facts)
        initial = set(facts)
        producers: dict[Port, CapabilityNode] = {}
        # 前向可达：每轮找出输入全已知且输出尚未生产的能力（注册序决胜已由 _producers 固化）。
        # 输出已由初始 facts 提供的能力不参与生产（原型行为：c.output not in known 直接跳过）
        while True:
            ready = [
                c
                for c in self._nodes.values()
                if c.output not in producers and c.output not in initial and all(port in known for _, port in c.inputs)
            ]
            if not ready:
                break
            for c in ready:
                producers.setdefault(c.output, c)
                known.add(c.output)

        if collect:
            # 目标 = 已知端口中所有 goal 的子端口（facts 里的也包括：原型行为）
            targets = [p for p in sorted(known) if self._is_subtype(p, goal)]
        else:
            targets = [goal]

        if not targets or any(t not in known for t in targets):
            raise NoPlan(f"unreachable {goal}: missing input or cycle")

        # 反向闭包：只保留目标依赖的能力（原型 reversed(producers.items()) 的裁剪语义）
        needed: set[Port] = set(targets)
        for _port, cap in reversed(list(producers.items())):
            if cap.output in needed:
                needed.update(port for _, port in cap.inputs)

        steps = [c for c in producers.values() if c.output in needed]
        pruned = [c.name for c in producers.values() if c.output not in needed]
        return PlanResult(steps=steps, targets=targets, pruned=pruned)

    # ---- 执行（原型 run 的移植 + steps DSL 分派钩子） ----

    def run(
        self,
        goal: Port,
        facts: dict[Port, object],
        *,
        collect: bool = False,
        step_executor: Callable[[CapabilityNode, dict[Port, object]], object] | None = None,
    ) -> tuple[list[object], list[str]]:
        """执行计划。step_executor 不为空时（本体轨 steps DSL）由其产出节点结果。

        返回 (结果列表, trace)。facts 直接消费调用方传入的 dict（API 层从 JSON 端口构造）。
        """
        result = self.plan(goal, facts.keys(), collect=collect)
        working = dict(facts)
        trace: list[str] = []
        for cap in result.steps:
            if cap.handler is not None:
                value = cap.handler(**{k: working[t] for k, t in cap.inputs})
            elif step_executor is not None:
                value = step_executor(cap, {k: working[t] for k, t in cap.inputs})
            else:  # pragma: no cover — register_node 已排除 handler/steps 双空
                raise NoPlan(f"capability {cap.name} is not executable")
            if cap.output_type is not None and type(value) is not cap.output_type:
                raise TypeError(f"invalid output from {cap.name}: expected {cap.output_type.__name__}")
            working[cap.output] = value
            trace.append(cap.name)
        return [working[t] for t in result.targets], trace
