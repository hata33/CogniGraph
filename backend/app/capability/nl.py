"""自然语言 → 目标端口 + facts 绑定（NL 入口的第一步：resolve，不直接执行）。

诚实边界：
- LLM 给的 goal 端口必须真实可产出（graph.can_produce），否则报 422 并返回候选端口，不猜
- 实体绑定走本体实例库精确/前缀匹配（service.find_instances_by_name），LLM 只提供名字候选
- LLM 抽取的数值事实全部标注 llm_extracted，执行前由用户在 UI 确认
- 解析失败的输入端口如实返回 unbound_ports，不虚构补齐
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.llm.gateway import LLMGateway

from .domains import build_fact
from .graph import CapabilityGraph, Port


class ResolveError(ValueError):
    """goal 端口不可产出。candidates = 图中可产出端口清单。"""

    def __init__(self, message: str, candidates: list[Port]) -> None:
        super().__init__(message)
        self.candidates = candidates


@dataclass
class ResolveResult:
    goal: Port
    reason: str | None = None
    # port → {"value": ..., "source": "instance"|"llm_numeric", "llm_extracted": bool}
    facts: dict[Port, dict[str, Any]] = field(default_factory=dict)
    matched_instances: list[dict[str, Any]] = field(default_factory=list)
    unbound_ports: list[Port] = field(default_factory=list)
    raw_llm: dict[str, Any] | None = None


def resolve_nl(
    graph: CapabilityGraph,
    gateway: LLMGateway,
    text: str,
    db: Session | None = None,
    ontology_version_id: int | None = None,
) -> ResolveResult:
    catalog = [
        {
            "name": n.name,
            "inputs": [port for _, port in n.inputs],
            "output": n.output,
            "domain": n.domain,
        }
        for n in graph.nodes
    ]
    hierarchy = [
        {"child": child, "parent": parent}
        for child, parents in sorted(graph.parents.items())
        for parent in sorted(parents)
    ]
    prompt = (
        "你是能力编排解析器。把用户的自然语言请求解析成能力图的目标端口与可用事实。\n"
        '只输出 JSON：{"goal": "目标端口名", "reason": "一句话理由", '
        '"entities": ["文本中提到的业务主体名"], "numeric_facts": {"端口名": 数值}}。\n'
        "goal 必须来自下面的端口清单（含继承端口）；entities 是可能在本体实例库里的主体名；"
        "numeric_facts 只放文本中明确出现的数值端口，不要编造。\n\n"
        f"ports: {json.dumps(graph.candidate_ports(), ensure_ascii=False)}\n"
        f"capabilities: {json.dumps(catalog, ensure_ascii=False)}\n"
        f"hierarchy: {json.dumps(hierarchy, ensure_ascii=False)}\n"
        f"request: {text}"
    )
    chat = gateway.chat([{"role": "user", "content": prompt}], task="planning", json_mode=True, temperature=0)
    parsed = chat.json()

    goal = parsed.get("goal")
    if not isinstance(goal, str) or not graph.can_produce(goal):
        raise ResolveError(
            f"unresolvable goal port: {goal!r} (not producible in capability graph)",
            candidates=graph.candidate_ports(),
        )

    result = ResolveResult(goal=goal, reason=parsed.get("reason"), raw_llm=parsed)

    # 实体绑定：本体实例库按名字匹配（LLM 只给候选名，匹配以库为准）
    if db is not None and ontology_version_id is not None:
        from app.ontology import service as svc
        from app.ontology.models import Concept

        concepts = {c.id: c for c in db.query(Concept).filter(Concept.version_id == ontology_version_id).all()}
        for name in parsed.get("entities") or []:
            if not isinstance(name, str):
                continue
            for inst in svc.find_instances_by_name(db, ontology_version_id, name):
                concept = concepts.get(inst.concept_id)
                if concept is None:
                    continue
                result.matched_instances.append(
                    {
                        "instance_id": inst.id,
                        "name": inst.name,
                        "concept": concept.slug,
                        "external_id": inst.external_id,
                    }
                )
                result.facts.setdefault(
                    concept.slug,
                    {
                        "value": {"name": inst.name, **(inst.attributes or {})},
                        "source": "instance",
                        "llm_extracted": False,
                    },
                )

    # 数值事实：LLM 抽取，逐条标注 llm_extracted；示例领域端口尝试构造 dataclass
    for port, value in (parsed.get("numeric_facts") or {}).items():
        if not isinstance(port, str):
            continue
        if isinstance(value, dict):
            fact = build_fact(port, value)
        else:
            fact = value
        result.facts.setdefault(
            port,
            {"value": fact if fact is not None else value, "source": "llm_numeric", "llm_extracted": True},
        )

    # unbound：goal 生产链上缺失且无生产者的端口
    result.unbound_ports = graph.missing_inputs(goal, list(result.facts))
    return result
