"""steps DSL 执行器（ADR-005 四前缀：builtin. / tool. / capability. / llm.）。

- builtin.*：纯函数注册表（无副作用，与规则引擎同哲学）
- tool.*：Agent 只读工具（复用 app/agent/builtin_tools 的注册表，传 ontology_version_id）
- llm.*：LLM 网关（gateway.chat，task 从 step spec 读，默认 "chat"）
- capability.*：递归调用能力图 run

with 参数支持 $input.x / $steps.<id> 引用（validator.py 已约束引用只能向前）。
工具错误按 ADR-009 作为结果值（{"error": ...}）不中断执行；每步前后 emit Event（ADR-007）。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from app.agent.events import Emitter
from app.llm.gateway import LLMGateway

from .graph import CapabilityGraph, CapabilityNode, Port


class StepError(RuntimeError):
    """步骤无法执行（缺注册/缺参数）。区别于工具错误（ADR-009，后者作为结果值）。"""


def _resolve(value: Any, input_data: dict[str, Any], step_results: dict[str, Any]) -> Any:
    """解析 with 参数：$input.x → 输入端口值；$steps.id → 前序步骤结果；其余字面量。"""
    if isinstance(value, str) and value.startswith("$input."):
        key = value[len("$input.") :]
        if key not in input_data:
            raise StepError(f"missing input port: {key}")
        return input_data[key]
    if isinstance(value, str) and value.startswith("$steps."):
        sid = value[len("$steps.") :]
        if sid not in step_results:
            raise StepError(f"reference to undefined or later step: $steps.{sid}")
        return step_results[sid]
    if isinstance(value, dict):
        return {k: _resolve(v, input_data, step_results) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, input_data, step_results) for v in value]
    return value


# ---- builtin.* 纯函数注册表 ----


def _builtin_collect(input_data: dict[str, Any], args: dict[str, Any]) -> Any:
    """facts.collect：把若干输入聚合成列表（按 $steps 引用顺序）。"""
    return args.get("items", [])


def _builtin_project(input_data: dict[str, Any], args: dict[str, Any]) -> Any:
    """facts.project：从对象里投影字段子集。"""
    obj = args.get("obj") or {}
    keys = args.get("keys") or []
    return {k: obj.get(k) for k in keys}


def _builtin_rule_set(input_data: dict[str, Any], args: dict[str, Any]) -> Any:
    """rule_set：调本体规则引擎对 facts 应用规则清单（确定性，无 LLM，ADR-006）。"""
    args = dict(args)
    rules = args.get("rules") or []
    facts = args.get("facts") or {}
    db = input_data.get("__db__")
    version_id = input_data.get("__ontology_version_id__")
    if db is None or version_id is None:
        raise StepError("rule_set requires __db__ and __ontology_version_id__ in input context")
    from app.ontology import service as svc

    return svc.apply_rules_for_version(db, version_id, facts, codes=list(rules))


BUILTIN_STEPS: dict[str, Callable[[dict[str, Any], dict[str, Any]], Any]] = {
    "builtin.collect": _builtin_collect,
    "builtin.project": _builtin_project,
    "builtin.rule_set": _builtin_rule_set,
}


def make_step_executor(
    graph: CapabilityGraph,
    gateway: LLMGateway,
    emitter: Emitter | None = None,
    tool_registry: Any = None,
) -> Callable[[CapabilityNode, dict[Port, Any]], Any]:
    """构造 CapabilityGraph.run 所需的 step_executor 闭包。"""

    def execute(cap: CapabilityNode, input_data: dict[Port, Any]) -> Any:
        step_results: dict[str, Any] = {}
        for step in cap.steps or ():
            sid = step.get("id") or ""
            uses = step.get("uses") or ""
            try:
                args = _resolve(step.get("with") or {}, input_data, step_results)
                value = _dispatch(uses, args, input_data, graph, gateway, tool_registry, execute)
            except Exception as e:  # noqa: BLE001 — ADR-009：步骤错误作为结果值（含 $refs 解析失败）
                value = {"error": f"{type(e).__name__}: {e}"}
            if emitter:
                emitter.emit(
                    "capability_step_start", iteration=0, data={"capability": cap.name, "step": sid, "uses": uses}
                )
            step_results[sid] = value
            if emitter:
                emitter.emit(
                    "capability_step_end",
                    iteration=0,
                    data={
                        "capability": cap.name,
                        "step": sid,
                        "error": bool(isinstance(value, dict) and "error" in value),
                    },
                )
        # 输出端口 = 最后一步的结果（单产出；多步骤链的终点）
        last_id = cap.steps[-1].get("id") if cap.steps else "out"
        return step_results.get(last_id)

    return execute


def _dispatch(
    uses: str,
    args: dict[str, Any],
    input_data: dict[Port, Any],
    graph: CapabilityGraph,
    gateway: LLMGateway,
    tool_registry: Any,
    step_executor: Callable[[CapabilityNode, dict[Port, Any]], Any],
) -> Any:
    if uses.startswith("builtin."):
        fn = BUILTIN_STEPS.get(uses)
        if fn is None:
            raise StepError(f"unregistered builtin step: {uses}")
        return fn(input_data, args)
    if uses.startswith("tool."):
        if tool_registry is None:
            raise StepError("tool step requires a tool registry")
        tool = tool_registry.find(uses[len("tool.") :])
        if tool is None:
            raise StepError(f"unknown tool: {uses}")
        return tool.invoke(args)
    if uses.startswith("llm."):
        task = uses[len("llm.") :] or "chat"
        prompt = args.pop("prompt", "")
        messages = [
            {"role": "user", "content": prompt if isinstance(prompt, str) else json.dumps(prompt, ensure_ascii=False)}
        ]
        result = gateway.chat(messages, task=task, json_mode=bool(args.pop("json_mode", False)), temperature=0)
        return result.content
    if uses.startswith("capability."):
        target = uses[len("capability.") :]
        node = graph.node(target) or graph.producer_of(target)
        if node is None:
            raise StepError(f"unknown capability: {uses}")
        results, _trace = graph.run(node.output, dict(args), step_executor=step_executor)
        return results[0] if results else None
    raise StepError(f"bad step uses: {uses}")
