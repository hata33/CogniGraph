"""能力图 API：规划 / 执行 / 图结构（阶段 4 ADR-005 执行器）。"""

import dataclasses
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agent.events import Emitter, InMemorySink
from app.capability import (
    CapabilityGraph,
    NoPlan,
    PlanResult,
    build_snapshot,
    global_graph,
    make_step_executor,
    plan_hybrid,
)

# 示例领域（Finance/SupplyChain）随路由导入注册进全局图——保证 /graph /plan /resolve 开箱可演示
from app.capability.domains import register_example_domains as _register_example_domains
from app.core.db import get_db
from app.llm.gateway import LLMGateway
from app.ontology.service import OntologyError

_register_example_domains(global_graph())

router = APIRouter(prefix="/api/capabilities", tags=["capabilities"])


def _gateway(db: Session) -> LLMGateway:
    return LLMGateway()


def _plan_to_dict(plan: PlanResult) -> dict[str, Any]:
    return {
        "steps": [_node_to_dict(n) for n in plan.steps],
        "targets": list(plan.targets),
        "pruned": list(plan.pruned),
    }


def _node_to_dict(n) -> dict[str, Any]:
    return {
        "name": n.name,
        "domain": n.domain,
        "inputs": [port for _, port in n.inputs],
        "output": n.output,
        "executable": n.handler is not None or n.steps is not None,
        "has_steps": n.steps is not None,
    }


def _graph_to_dict(graph: CapabilityGraph) -> dict[str, Any]:
    return {
        "nodes": [_node_to_dict(n) for n in graph.nodes],
        # 端口继承边（子 → 父），前端可据此画类型层级
        "hierarchy": [
            {"child": child, "parent": parent}
            for child, parents in sorted(graph.parents.items())
            for parent in sorted(parents)
        ],
    }


class PlanIn(BaseModel):
    goal: str
    facts: list[str]
    ontology_version_id: int | None = None
    collect: bool = False
    allow_llm: bool = False


@router.post("/plan")
def plan(req: PlanIn, db: Session = Depends(get_db)):
    """干跑规划：确定性优先（allow_llm 时 NoPlan 回退 LLM），来源如实标注。"""
    snapshot = build_snapshot(db, req.ontology_version_id, base=global_graph())
    try:
        hybrid = plan_hybrid(
            snapshot.graph,
            req.goal,
            req.facts,
            _gateway(db) if req.allow_llm else None,
            collect=req.collect,
            allow_llm=req.allow_llm,
        )
    except NoPlan as e:
        raise HTTPException(422, {"message": str(e), "source": "none"}) from e
    out: dict[str, Any] = {"source": hybrid.source, "conflicts": snapshot.conflicts}
    if hybrid.source == "deterministic":
        out["plan"] = _plan_to_dict(hybrid.result)
    else:
        out["plan"] = _plan_to_dict(hybrid.result)
        out["llm_reason"] = hybrid.llm_reason
    return out


class RunIn(BaseModel):
    goal: str
    facts: dict[str, Any]
    ontology_version_id: int | None = None
    collect: bool = False


@router.post("/run")
def run(req: RunIn, db: Session = Depends(get_db)):
    """执行：本体轨能力走 steps DSL 解释器，代码轨直接调 handler。

    facts 的键为端口名（代码轨=类型名 / 本体轨=端口 slug）；代码轨节点做输出类型校验。
    """
    snapshot = build_snapshot(db, req.ontology_version_id, base=global_graph())
    graph = snapshot.graph
    node = graph.producer_of(req.goal)
    if node is None:
        raise HTTPException(404, f"no capability produces port {req.goal!r}")

    facts = _materialize(graph, req.facts)
    sink = InMemorySink()
    emitter = Emitter(run_id="capability-run", sink=sink)
    executor = make_step_executor(graph, _gateway(db), emitter=emitter)
    try:
        results, trace = graph.run(
            req.goal,
            facts,
            collect=req.collect,
            step_executor=executor,
        )
    except NoPlan as e:
        raise HTTPException(422, {"message": str(e)}) from e
    except TypeError as e:
        raise HTTPException(422, {"message": str(e)}) from e

    return {
        "results": [_jsonify(r) for r in results],
        "trace": trace,
        "conflicts": snapshot.conflicts,
        "events": [e.to_dict() if hasattr(e, "to_dict") else e for e in sink.events],
    }


def _materialize(graph: CapabilityGraph, facts: dict[str, Any]) -> dict[str, Any]:
    """把 JSON facts 变成代码轨 handler 可消费的值：若端口对应已知 output_type（dataclass）则构造实例。"""
    out: dict[str, Any] = {}
    for port, value in facts.items():
        producer = graph.producer_of(port)
        output_type = producer.output_type if producer else None
        if output_type is not None and isinstance(value, dict) and not isinstance(value, output_type):
            try:
                value = output_type(**value)
            except TypeError:
                pass  # 构造失败就按原值传（本体轨端口无类型约束）
        out[port] = value
    return out


def _jsonify(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {"__type__": type(value).__name__, **{k: _jsonify(v) for k, v in dataclasses.asdict(value).items()}}
    if isinstance(value, dict):
        return {k: _jsonify(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonify(v) for v in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class GraphIn(BaseModel):
    ontology_version_id: int | None = None


@router.get("/graph")
def graph_view(ontology_version_id: int | None = None, db: Session = Depends(get_db)):
    """能力图结构（节点 + 端口继承边），供前端可视化。"""
    try:
        snapshot = build_snapshot(db, ontology_version_id, base=global_graph())
    except OntologyError as e:
        raise HTTPException(e.status, {"message": str(e)}) from e
    return _graph_to_dict(snapshot.graph) | {"conflicts": snapshot.conflicts}


class ResolveIn(BaseModel):
    text: str
    ontology_version_id: int | None = None


@router.post("/resolve")
def resolve(req: ResolveIn, db: Session = Depends(get_db)):
    """自然语言 → 目标端口 + facts 绑定（不执行；数值事实标注 llm_extracted 待确认）。"""
    from app.capability.nl import ResolveError, resolve_nl

    try:
        snapshot = build_snapshot(db, req.ontology_version_id, base=global_graph())
        result = resolve_nl(
            snapshot.graph,
            _gateway(db),
            req.text,
            db=db,
            ontology_version_id=req.ontology_version_id,
        )
    except ResolveError as e:
        raise HTTPException(422, {"message": str(e), "candidates": e.candidates}) from e
    except OntologyError as e:
        raise HTTPException(e.status, {"message": str(e)}) from e
    return {
        "goal": result.goal,
        "reason": result.reason,
        "facts": result.facts,
        "matched_instances": result.matched_instances,
        "unbound_ports": result.unbound_ports,
        "conflicts": snapshot.conflicts,
    }
