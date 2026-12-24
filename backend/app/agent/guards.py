"""Execution Guard：工具执行前的拦截策略。可组合。

Verdict：
- allowed=True：放行
- allowed=False, fatal=False：软拦截。{"error": reason} 喂回模型，让它换工具或改参数
- allowed=False, fatal=True：硬拦截。结束 run，status = blocked / budget_exceeded / max_iterations
- allowed=True, cached_result 不为 None：幂等命中，直接返回缓存，不执行
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.state import STATUS_BUDGET_EXCEEDED, STATUS_MAX_ITERATIONS, AgentState
from app.agent.tools import canonical_key


@dataclass
class Verdict:
    allowed: bool
    fatal: bool = False
    reason: str | None = None
    cached_result: Any = None
    status: str | None = None  # fatal 时写入 state.status
    guard: str = ""


class Guard:
    name = "guard"

    def check(self, state: AgentState, call: dict[str, Any]) -> Verdict:  # pragma: no cover - 接口
        raise NotImplementedError


@dataclass
class MaxIterationsGuard(Guard):
    name = "max_iterations"
    limit: int = 10

    def check(self, state: AgentState, call: dict[str, Any]) -> Verdict:
        if state.iteration >= self.limit:
            return Verdict(
                False, True, f"reached max iterations ({self.limit})", status=STATUS_MAX_ITERATIONS, guard=self.name
            )
        return Verdict(True, guard=self.name)


@dataclass
class TokenBudgetGuard(Guard):
    name = "token_budget"
    limit: int = 50_000

    def check(self, state: AgentState, call: dict[str, Any]) -> Verdict:
        used = state.usage.total_tokens
        if used >= self.limit:
            return Verdict(
                False,
                True,
                f"token budget exhausted ({used}/{self.limit})",
                status=STATUS_BUDGET_EXCEEDED,
                guard=self.name,
            )
        return Verdict(True, guard=self.name)


@dataclass
class ToolAllowlistGuard(Guard):
    """只允许白名单内的工具。软拦截：告诉模型这个工具不可用。"""

    name = "tool_allowlist"
    allow: set[str] = field(default_factory=set)

    def check(self, state: AgentState, call: dict[str, Any]) -> Verdict:
        if call["name"] not in self.allow:
            return Verdict(
                False,
                False,
                f"tool '{call['name']}' is not available in this run. allowed: {sorted(self.allow)}",
                guard=self.name,
            )
        return Verdict(True, guard=self.name)


@dataclass
class IdempotencyGuard(Guard):
    """同一 (tool, canonical args) 在本 run 已成功执行过 → 直接返回缓存。

    只对 tool.idempotent=True 的工具生效；有副作用的工具（requires_approval 常见）不缓存。
    """

    name = "idempotency"

    def check(self, state: AgentState, call: dict[str, Any]) -> Verdict:
        key = canonical_key(call["name"], call["arguments"])
        if key in state.executed:
            return Verdict(True, reason="idempotent hit", cached_result=state.executed[key], guard=self.name)
        return Verdict(True, guard=self.name)


class GuardChain:
    """按顺序检查。第一个不允许的 verdict 胜出。幂等命中需要同时放行，所以单独处理。"""

    def __init__(self, *guards: Guard) -> None:
        self.guards = guards

    def check(self, state: AgentState, call: dict[str, Any]) -> Verdict:
        cached = None
        for g in self.guards:
            v = g.check(state, call)
            if not v.allowed:
                return v
            if v.cached_result is not None or v.reason == "idempotent hit":
                cached = v
        return cached or Verdict(True, guard="chain")
