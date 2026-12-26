"""事件模型。Runtime 的唯一副作用：不直接写 Trace 表、不推 SSE，只调 sink.on_event()。

事件是树结构：run → iteration → (llm | guard | tool)。Trace Viewer 按 parent 画瀑布图。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

# 事件类型
RUN_STARTED = "run_started"
ITERATION_STARTED = "iteration_started"
LLM_CALLED = "llm_called"
LLM_RESPONDED = "llm_responded"
CONTEXT_ASSEMBLED = "context_assembled"
MEMORY_RECALLED = "memory_recalled"
PLAN_CREATED = "plan_created"
SKILL_ACTIVATED = "skill_activated"
EVIDENCE_ATTACHED = "evidence_attached"
GUARD_CHECKED = "guard_checked"
APPROVAL_REQUESTED = "approval_requested"
APPROVAL_RECEIVED = "approval_received"
TOOL_CALLED = "tool_called"
TOOL_RETURNED = "tool_returned"
CHECKPOINT_SAVED = "checkpoint_saved"
RUN_COMPLETED = "run_completed"
RUN_FAILED = "run_failed"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def new_run_id() -> str:
    return f"r_{uuid.uuid4().hex[:12]}"


@dataclass
class Event:
    type: str
    run_id: str
    seq: int
    ts: str = field(default_factory=_now)
    iteration: int | None = None
    parent: str | None = None  # 如 "iteration:2"
    data: dict[str, Any] = field(default_factory=dict)
    duration_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def id(self) -> str:
        return f"{self.type}:{self.seq}"


class EventSink(Protocol):
    def on_event(self, event: Event) -> None: ...


class InMemorySink:
    """测试与同步消费用。保留全部事件。"""

    def __init__(self) -> None:
        self.events: list[Event] = []

    def on_event(self, event: Event) -> None:
        self.events.append(event)

    def of_type(self, *types: str) -> list[Event]:
        return [e for e in self.events if e.type in types]

    def types(self) -> list[str]:
        return [e.type for e in self.events]


class CompositeSink:
    """扇出到多个 sink。某个 sink 抛异常不影响 Runtime（观测不能拖垮主流程）。"""

    def __init__(self, *sinks: EventSink) -> None:
        self.sinks = sinks

    def on_event(self, event: Event) -> None:
        for s in self.sinks:
            try:
                s.on_event(event)
            except Exception:  # noqa: BLE001
                pass


class Emitter:
    """Runtime 内部用：维护 seq 和 parent，提供计时。"""

    def __init__(self, run_id: str, sink: EventSink, start_seq: int = 0) -> None:
        self.run_id = run_id
        self.sink = sink
        self._seq = start_seq

    def emit(
        self,
        type_: str,
        *,
        iteration: int | None = None,
        parent: str | None = None,
        data: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> Event:
        self._seq += 1
        ev = Event(
            type=type_,
            run_id=self.run_id,
            seq=self._seq,
            iteration=iteration,
            parent=parent,
            data=data or {},
            duration_ms=duration_ms,
        )
        self.sink.on_event(ev)
        return ev

    def timed(
        self, type_: str, *, iteration: int | None = None, parent: str | None = None, data: dict[str, Any] | None = None
    ) -> _Timer:
        return _Timer(self, type_, iteration, parent, data or {})


class _Timer:
    def __init__(
        self, em: Emitter, type_: str, iteration: int | None, parent: str | None, data: dict[str, Any]
    ) -> None:
        self.em, self.type, self.iteration, self.parent, self.data = em, type_, iteration, parent, data
        self._t0 = time.perf_counter()

    def __enter__(self) -> _Timer:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.data.pop("_", None)
        if exc is not None:
            self.data.setdefault("error", f"{exc_type.__name__}: {exc}")
        self.em.emit(
            self.type,
            iteration=self.iteration,
            parent=self.parent,
            data=self.data,
            duration_ms=int((time.perf_counter() - self._t0) * 1000),
        )


class QueueSink:
    """线程安全的队列 sink：后台线程跑 Agent，SSE 生成器消费事件。"""

    def __init__(self) -> None:
        import queue

        self.q: queue.Queue = queue.Queue()
        self.closed = False

    def on_event(self, event: Event) -> None:
        self.q.put(event)

    def drain(self) -> list[Event]:
        out = []
        while True:
            try:
                out.append(self.q.get_nowait())
            except Exception:  # queue.Empty
                break
        return out
