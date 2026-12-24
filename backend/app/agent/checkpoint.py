"""Checkpoint 存储。Protocol 留给 Redis / PG，V0.2 用 SQLite/PG 共用的表。

保留全部历史（run_id, iteration 联合主键），不覆盖——回放"第 3 轮时 Agent 看到了什么"需要它。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Protocol

from sqlalchemy import JSON, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.agent.state import AgentState
from app.core.db import Base


class AgentRun(Base):
    """一次 run 的元信息与最终状态。事件与 checkpoint 按 run_id 关联。"""

    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    task: Mapped[str] = mapped_column(Text)
    agent_name: Mapped[str] = mapped_column(String(64), default="default")
    status: Mapped[str] = mapped_column(String(32), index=True)
    iteration: Mapped[int] = mapped_column(Integer, default=0)
    final_content: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    usage: Mapped[dict] = mapped_column(JSON, default=dict)
    config: Mapped[dict] = mapped_column(JSON, default=dict)  # max_iterations / budget / tools 快照
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class AgentCheckpoint(Base):
    __tablename__ = "agent_checkpoints"

    run_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    iteration: Mapped[int] = mapped_column(Integer, primary_key=True)
    status: Mapped[str] = mapped_column(String(32))
    state: Mapped[dict] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(String(32))  # iteration_end / approval / manual
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class AgentEvent(Base):
    """事件落库。Observability 的原始数据；Evaluation 从这里取轨迹。"""

    __tablename__ = "agent_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(32), index=True)
    iteration: Mapped[int | None] = mapped_column(Integer)
    parent: Mapped[str | None] = mapped_column(String(32))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    ts: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC))
    __table_args__ = ({"sqlite_autoincrement": True},)


class CheckpointStore(Protocol):
    def save(self, state: AgentState, reason: str) -> None: ...

    def load(self, run_id: str, iteration: int | None = None) -> AgentState | None: ...

    def list(self, run_id: str) -> list[int]: ...


class DBCheckpointStore:
    def __init__(self, db: Session) -> None:
        self.db = db

    def save(self, state: AgentState, reason: str) -> None:
        existing = self.db.get(AgentCheckpoint, (state.run_id, state.iteration))
        if existing:
            existing.state = state.to_dict()
            existing.status = state.status
            existing.reason = reason
        else:
            self.db.add(
                AgentCheckpoint(
                    run_id=state.run_id,
                    iteration=state.iteration,
                    status=state.status,
                    state=state.to_dict(),
                    reason=reason,
                )
            )
        self.db.commit()

    def load(self, run_id: str, iteration: int | None = None) -> AgentState | None:
        if iteration is not None:
            cp = self.db.get(AgentCheckpoint, (run_id, iteration))
        else:
            cp = (
                self.db.query(AgentCheckpoint)
                .filter(AgentCheckpoint.run_id == run_id)
                .order_by(AgentCheckpoint.iteration.desc())
                .first()
            )
        return AgentState.from_dict(dict(cp.state)) if cp else None

    def list(self, run_id: str) -> list[int]:
        rows = (
            self.db.query(AgentCheckpoint.iteration)
            .filter(AgentCheckpoint.run_id == run_id)
            .order_by(AgentCheckpoint.iteration)
            .all()
        )
        return [r[0] for r in rows]


class InMemoryCheckpointStore:
    """测试用。"""

    def __init__(self) -> None:
        self._data: dict[tuple[str, int], tuple[AgentState, str]] = {}

    def save(self, state: AgentState, reason: str) -> None:
        self._data[(state.run_id, state.iteration)] = (state, reason)

    def load(self, run_id: str, iteration: int | None = None) -> AgentState | None:
        if iteration is not None:
            t = self._data.get((run_id, iteration))
            return t[0] if t else None
        items = [v for k, v in self._data.items() if k[0] == run_id]
        return max(items, key=lambda t: t[0].iteration)[0] if items else None

    def list(self, run_id: str) -> list[int]:
        return sorted(k[1] for k in self._data if k[0] == run_id)
