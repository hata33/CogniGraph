"""Planning：任务拆分与动态重规划。

plan_first 模式：循环开始前用一次规划调用产出 JSON 计划（子任务 + 工具提示 + 完成标准），
计划进入 scratchpad 并作为 system 段注入后续每轮——Agent 从"走一步看一步"变成"照图行车"。
执行中每次工具返回后检查目标是否已可达成（replan 信号），必要时重规划一次（防循环）。

计划是提示不是硬约束：LLM 仍可自由调用工具；计划的价值在于降低目标漂移。
无模型 / 规划失败 → 降级为普通循环（不终止 run）。
"""

from __future__ import annotations

from typing import Any

PLAN_PROMPT = """把下面的任务拆解为可执行计划。

任务：{task}
可用工具：{tools}

只输出 JSON：
{{
  "subtasks": ["步骤1", "步骤2", ...],
  "tool_hints": ["建议使用的工具名", ...],
  "done_when": "满足什么条件即认为任务完成"
}}
subtasks 2~5 步，每步是一个可由工具调用或推理完成的动作。"""


def make_plan(gateway, task: str, tool_names: list[str], *, db=None) -> dict[str, Any] | None:
    """调用规划模型。失败返回 None（调用方降级），不抛异常。"""
    try:
        result = gateway.chat(
            [{"role": "user", "content": PLAN_PROMPT.format(task=task, tools=", ".join(tool_names))}],
            task="planning",
            json_mode=True,
            temperature=0.0,
            db=db,
        )
        data = result.json()
    except Exception:  # noqa: BLE001 — 规划是增强，失败降级
        return None
    subtasks = [str(s) for s in data.get("subtasks") or [] if str(s).strip()]
    if not subtasks:
        return None
    return {
        "subtasks": subtasks[:6],
        "tool_hints": [str(t) for t in data.get("tool_hints") or []],
        "done_when": str(data.get("done_when") or ""),
        "model": result.model,
    }


def plan_system_section(plan: dict[str, Any]) -> str:
    lines = ["[执行计划]"]
    for i, s in enumerate(plan["subtasks"], start=1):
        lines.append(f"{i}. {s}")
    if plan.get("done_when"):
        lines.append(f"完成标准：{plan['done_when']}")
    if plan.get("tool_hints"):
        lines.append(f"建议工具：{', '.join(plan['tool_hints'])}")
    lines.append("按计划推进；工具返回 error 时调整当前步骤，不要偏离目标。")
    return "\n".join(lines)


def should_replan(plan: dict[str, Any] | None, iteration: int, tool_errors_in_a_row: int) -> bool:
    """动态重规划信号：连续工具失败 ≥2 次且迭代过半（避免早退循环）。只重规划一次由调用方控制。"""
    return bool(plan) and tool_errors_in_a_row >= 2 and iteration >= 2
