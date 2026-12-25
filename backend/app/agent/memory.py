"""Agent 长期记忆：跨 run 的知识与偏好，BM25 检索，注入上下文。

与 scratchpad 的分工：
- AgentState.scratchpad 是 run 内的短期工作区（ReAct 的 Thought），随 run 结束
- MemoryStore 是跨 run 的长期记忆（事实 / 偏好 / 结论），显式 remember / recall

检索复用 rag.BM25Index——记忆量小（千级），零新算法；量大换向量检索只换索引实现。
Context Engine 的接入方式：run 开始时按任务召回 top-k 记忆，作为独立 system 段注入，
并在 context_assembled 事件的 sections 里可见（memory 段）。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base
from app.rag.bm25 import BM25Index


class AgentMemory(Base):
    __tablename__ = "agent_memories"

    id: Mapped[int] = mapped_column(primary_key=True)
    memory_id: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(16), default="fact")  # fact / preference / conclusion / note
    content: Mapped[str] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    run_id: Mapped[str | None] = mapped_column(String(32), index=True)  # 产生该记忆的 run
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC))


class MemoryStore:
    def __init__(self, db: Session) -> None:
        self.db = db
        self._index = BM25Index()
        self._rows: dict[str, AgentMemory] = {}
        for row in db.query(AgentMemory).order_by(AgentMemory.id).all():
            key = row.memory_id
            self._rows[key] = row
            self._index.add(key, f"{row.content} {' '.join(row.tags or [])}")

    def __len__(self) -> int:
        return len(self._rows)

    def remember(
        self, content: str, *, kind: str = "fact", tags: list[str] | None = None, run_id: str | None = None
    ) -> AgentMemory:
        if not content or not content.strip():
            raise ValueError("memory content is empty")
        row = AgentMemory(
            memory_id=f"m_{uuid.uuid4().hex[:10]}", kind=kind, content=content.strip(), tags=tags or [], run_id=run_id
        )
        self.db.add(row)
        self.db.commit()
        key = row.memory_id
        self._rows[key] = row
        self._index.add(key, f"{row.content} {' '.join(row.tags or [])}")
        return row

    def recall(self, query: str, *, top_k: int = 3, kind: str | None = None) -> list[AgentMemory]:
        """按内容检索。结果按 BM25 分数降序。"""
        hits = self._index.search(query, top_k=top_k * 2)
        out = []
        for key, _score in hits:
            row = self._rows.get(key)
            if row and (kind is None or row.kind == kind):
                out.append(row)
            if len(out) >= top_k:
                break
        return out

    def stats(self) -> dict[str, Any]:
        kinds: dict[str, int] = {}
        for r in self._rows.values():
            kinds[r.kind] = kinds.get(r.kind, 0) + 1
        return {"total": len(self._rows), "by_kind": kinds}

    def all(self) -> list[AgentMemory]:
        return list(self._rows.values())


def make_memory_tools(db: Session) -> list:
    """remember / recall_memory 工具：Agent 显式读写长期记忆。需要 DB session。"""
    from app.agent.tools import tool

    def _store() -> MemoryStore:
        return MemoryStore(db)

    @tool(name="remember", description="把重要事实、结论或偏好存入长期记忆，跨会话可用。", tags=["memory"])
    def remember(content: str, kind: str = "fact") -> dict[str, Any]:
        """存入记忆。

        :param content: 要记住的内容（一句话）
        :param kind: fact / preference / conclusion / note
        """
        row = _store().remember(content, kind=kind)
        return {"ok": True, "memory_id": row.memory_id}

    @tool(name="recall_memory", description="按关键词检索长期记忆（之前记住的事实、结论、偏好）。", tags=["memory"])
    def recall_memory(query: str, top_k: int = 3) -> dict[str, Any]:
        """检索记忆。

        :param query: 关键词或问题
        :param top_k: 返回条数
        """
        rows = _store().recall(query, top_k=min(top_k, 10))
        return {
            "memories": [{"id": r.memory_id, "kind": r.kind, "content": r.content} for r in rows],
            "count": len(rows),
        }

    return [remember, recall_memory]


def recall_prompt(records: list[AgentMemory]) -> str | None:
    """把召回的记忆格式化为注入上下文的 system 段。"""
    if not records:
        return None
    lines = [f"- [{r.kind}] {r.content}" for r in records]
    return "[长期记忆]\n" + "\n".join(lines)
