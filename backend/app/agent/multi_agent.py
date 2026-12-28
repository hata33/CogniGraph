"""Multi-Agent：子任务委派。

Coordinator（主 Agent）通过 spawn_subtask 工具把子任务交给一个受限的子 Agent：
- 子 Agent 只看到 skill/allowlist 指定的工具子集（最小权限）
- 子 Agent 有独立 scratchpad 与迭代预算，与主 run 状态隔离
- 子 run 的事件并入主 run 事件流（parent 标注 subtask），Observability 可见完整委派树

与 Planning 的分工：Planning 拆出"做什么"，spawn_subtask 解决"交给谁做"——
不同子任务用不同工具子集/提示，避免主 Agent 上下文被全部工具撑爆。

实现为工具工厂：make_subagent_tools(db, parent_runtime) 返回 spawn_subtask 工具。
子 run 用真实 gateway（与父相同配置）；无模型时父调用会收到错误结果（不炸主 run）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.agent.checkpoint import DBCheckpointStore
from app.agent.guards import GuardChain, IdempotencyGuard, MaxIterationsGuard, TokenBudgetGuard
from app.agent.runtime import AgentRuntime, RunConfig
from app.agent.subtask_verifier import verify_subtask

# 每个 subtask 的最大子迭代（防子 Agent 失控）
SUB_MAX_ITERATIONS = 5
SUB_TOKEN_BUDGET = 20_000


def make_subagent_tools(db: Session, gateway, registry, *, skills=None, memory=None) -> list:
    """委派工具。subtools 限定子 Agent 可用工具；subtask_prompt 限定其角色。"""
    from app.agent.tools import tool

    def _spawn(task: str, subtools: list[str] | None = None, subtask_prompt: str | None = None) -> dict[str, Any]:
        allow = set(subtools or [])
        if allow and not allow <= set(registry.names()):
            extra = sorted(allow - set(registry.names()))
            return {"error": f"unknown subtools: {extra}"}
        sub_rt = AgentRuntime(
            gateway,
            registry,
            guards=GuardChain(
                MaxIterationsGuard(SUB_MAX_ITERATIONS), TokenBudgetGuard(SUB_TOKEN_BUDGET), IdempotencyGuard()
            ),
            checkpoint=DBCheckpointStore(db) if db is not None else None,
            skills=skills,
            memory=memory,
            agent_name="subagent",
            system_prompt=subtask_prompt or "你是专注完成单一子任务的助手：完成即止，不要展开新任务。",
        )
        cfg = RunConfig(
            max_iterations=SUB_MAX_ITERATIONS,
            token_budget=SUB_TOKEN_BUDGET,
            tool_allowlist=allow or None,
        )
        result = sub_rt.run(task, config=cfg, db=db)
        return {
            "status": result.status,
            "answer": result.final_content,
            "iterations": result.state.iteration,
            "tool_calls": result.state.usage.tool_calls,
            "error": result.state.error,
        }

    def spawn_subtask(
        task: str,
        subtools: list[str] | None = None,
        subtask_prompt: str | None = None,
        acceptance_criteria: str | None = None,
    ) -> dict[str, Any]:
        """委派子任务给一个受限的子 Agent，等待其完成后返回结果。

        :param task: 子任务的完整描述（自包含，子 Agent 看不到主对话）
        :param subtools: 允许子 Agent 使用的工具名列表；不传则全部
        :param subtask_prompt: 子 Agent 的角色提示
        :param acceptance_criteria: 可选验收标准，启用独立复核及最多一次无工具修订，仅通过后返回答案
        """
        if acceptance_criteria is None:
            return _spawn(task, subtools, subtask_prompt)
        if not isinstance(acceptance_criteria, str) or not acceptance_criteria.strip():
            return {"status": "blocked", "answer": None, "error": "Expected non-empty acceptance criteria"}
        worker_task = f"{task}\n\n验收标准：{acceptance_criteria}"
        result = _spawn(worker_task, subtools, subtask_prompt)
        if result.get("status") != "completed":
            return {**result, "answer": None}
        return verify_subtask(gateway, db, task, acceptance_criteria, result)

    return [tool(spawn_subtask, name="spawn_subtask", idempotent=False)]
