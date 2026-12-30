"""Hybrid Planner：确定性规划优先，NoPlan 时可选 LLM 回退。

回退约束（诚实原则）：
- LLM 只能从已注册能力清单中选择并排序，输出经严格校验（名字必须存在、依赖端口必须在
  facts 或前序产出中）——不合法就如实抛 NoPlan，不用编造的计划蒙混。
- allow_llm=False 时直接抛 NoPlan（与原型行为一致）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.llm.gateway import LLMGateway

from .graph import CapabilityGraph, NoPlan, PlanResult, Port


@dataclass
class HybridPlan:
    result: PlanResult | None  # 确定性成功时的规划
    source: str  # "deterministic" | "llm" | "none"
    # LLM 回退时的执行序列（CapabilityNode 列表，已校验依赖可行性）
    llm_steps: list[str] = field(default_factory=list)
    llm_reason: str | None = None  # LLM 给的理由（原样保留，可为空）


def plan_hybrid(
    graph: CapabilityGraph,
    goal: Port,
    facts: list[Port],
    gateway: LLMGateway | None = None,
    *,
    collect: bool = False,
    allow_llm: bool = False,
) -> HybridPlan:
    deterministic_error: NoPlan | None = None
    try:
        result = graph.plan(goal, facts, collect=collect)
        return HybridPlan(result=result, source="deterministic")
    except NoPlan as e:
        deterministic_error = e
        if not allow_llm or gateway is None:
            raise

    catalog = [
        {"name": n.name, "inputs": [port for _, port in n.inputs], "output": n.output, "domain": n.domain}
        for n in graph.nodes
    ]
    prompt = (
        "你是能力规划器。以下是已注册的能力清单（JSON）与当前已知输入端口。"
        "目标端口无法被确定性规划覆盖，请选择并排序一个能力执行序列使目标可达。"
        '只输出 JSON：{"steps": ["能力全名", ...], "reason": "简短理由"}。'
        "每个能力必须来自清单；每个能力的 inputs 必须在初始 facts 或前序步骤产出中。"
        '如果确实无法达成，输出 {"steps": [], "reason": "原因"}。\n\n'
        f"capabilities: {_safe_json(catalog)}\n"
        f"facts: {_safe_json(sorted(set(facts)))}\n"
        f"goal: {goal}\n"
        f"collect: {collect}"
    )
    chat = gateway.chat(
        [{"role": "user", "content": prompt}],
        task="planning",
        json_mode=True,
        temperature=0,
    )
    parsed = chat.json()
    names = parsed.get("steps")
    reason = parsed.get("reason")
    if not isinstance(names, list):
        raise NoPlan(f"unreachable {goal}: llm planner returned no steps") from deterministic_error

    # 严格校验：能力必须存在；依赖必须在 facts 或前序产出中；终点必须覆盖 goal
    known = list(dict.fromkeys(facts))
    plan = PlanResult()
    seen: set[str] = set()
    for name in names:
        node = graph.node(name) if isinstance(name, str) else None
        if node is None or name in seen:
            raise NoPlan(
                f"unreachable {goal}: llm planner proposed unknown/duplicate capability {name!r}"
            ) from deterministic_error
        seen.add(name)
        missing = [port for _, port in node.inputs if port not in known]
        if missing:
            raise NoPlan(f"unreachable {goal}: {name} missing inputs {missing}") from deterministic_error
        known.append(node.output)
        plan.steps.append(node)
    covered = any(_covers(graph, p, goal) for p in known)
    if not covered:
        raise NoPlan(f"unreachable {goal}: llm plan does not reach goal") from deterministic_error

    if collect:
        plan.targets = [p for p in known if graph.is_subtype(p, goal)]
    else:
        plan.targets = [goal]
    return HybridPlan(result=plan, source="llm", llm_steps=list(names), llm_reason=reason)


def _covers(graph: CapabilityGraph, port: Port, goal: Port) -> bool:
    return graph.is_subtype(port, goal)


def _safe_json(obj: Any) -> str:
    import json

    return json.dumps(obj, ensure_ascii=False)
