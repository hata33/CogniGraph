"""Agent 状态。必须可 JSON 序列化——Checkpoint 存的就是它。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# 状态机：running ⇄ waiting_human → completed | failed | max_iterations | budget_exceeded | blocked
STATUS_RUNNING = "running"
STATUS_WAITING_HUMAN = "waiting_human"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_MAX_ITERATIONS = "max_iterations"
STATUS_BUDGET_EXCEEDED = "budget_exceeded"
STATUS_BLOCKED = "blocked"

TERMINAL_STATUSES = {STATUS_COMPLETED, STATUS_FAILED, STATUS_MAX_ITERATIONS, STATUS_BUDGET_EXCEEDED, STATUS_BLOCKED}


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0

    def add_llm(self, prompt: int, completion: int) -> None:
        self.prompt_tokens += prompt
        self.completion_tokens += completion
        self.llm_calls += 1

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


@dataclass
class AgentState:
    """一次 run 的完整状态。messages 用 OpenAI 格式，便于直接喂给模型。"""

    run_id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    scratchpad: dict[str, Any] = field(default_factory=dict)
    iteration: int = 0
    status: str = STATUS_RUNNING
    final_content: str | None = None
    error: str | None = None
    pending_approval: dict[str, Any] | None = None  # {"tool_call": {...}, "requested_at": ...}
    # V0.8 HITL 工具批次：同一轮 assistant.tool_calls 的全部调用与批内游标。
    # 审批暂停时持久化整批，恢复后从 cursor 续跑剩余工具——保证每个 tool_call_id 都有 tool 结果。
    tool_batch: list[dict[str, Any]] | None = None
    tool_batch_cursor: int = 0  # 下一个待处理的 tool_call 下标
    usage: Usage = field(default_factory=Usage)
    # 幂等缓存：IdempotencyGuard 用。key = canonical(tool, args)
    executed: dict[str, Any] = field(default_factory=dict)
    # Context Engine：每轮模型实际看到的上下文摘要（iteration → summary）。Inspector / 回放用。
    context_snapshots: dict[str, Any] = field(default_factory=dict)

    # ---- 序列化 ----

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> AgentState:
        usage = Usage(**d.pop("usage", {}))
        return cls(usage=usage, **d)

    def to_json(self) -> str:
        import json

        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_json(cls, s: str) -> AgentState:
        import json

        return cls.from_dict(json.loads(s))

    # ---- 便捷 ----

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    def add_message(self, **msg: Any) -> None:
        self.messages.append(msg)


def new_state(run_id: str, system_prompt: str | None, task: str) -> AgentState:
    s = AgentState(run_id=run_id)
    if system_prompt:
        s.add_message(role="system", content=system_prompt)
    s.add_message(role="user", content=task)
    return s
