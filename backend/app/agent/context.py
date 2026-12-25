"""Context Engine：每次模型调用前，决定"模型看到什么"。

Runtime 现在直接把 state.messages + 全部工具 schema 喂给模型。工具一多、历史一长就浪费 token，
而且无法回答"为什么模型在这个决策点拿到了这些信息"。

ContextPlanner.assemble() 在中间插一层：
  1. 估算每段 token
  2. 按预算分配 system / tools / history
  3. 超预算的历史压缩（tool 结果截断 → 合并旧轮次）
  4. 按策略筛选工具
  5. 产出 ContextBundle（可序列化，进 Checkpoint 和 context_assembled 事件）

V0.2 不做：Evidence Ranking、Memory Retrieval、LLM 压缩（依赖 RAG / Memory，V0.5）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

from app.agent.tools import ToolRegistry

# ---------- token 估算 ----------


def estimate_tokens(text: str) -> int:
    """保守估算。中文按字计，其他按 4 字符 1 token。空串 0。

    保守 = 偏高估计，这样预算更安全。真实 tokenizer 留给 V0.5 按 model 配置。
    """
    if not text:
        return 0
    cjk = sum(
        1 for ch in text if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef"
    )
    other = len(text) - cjk
    return cjk + (other + 3) // 4


def estimate_message_tokens(msg: dict[str, Any]) -> int:
    """单条消息：content + tool_calls 的 arguments + 结构开销（role 等约 4 token）。"""
    total = 4
    content = msg.get("content")
    if isinstance(content, str):
        total += estimate_tokens(content)
    elif content is not None:
        total += estimate_tokens(json.dumps(content, ensure_ascii=False, default=str))
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        total += estimate_tokens(fn.get("name", "")) + estimate_tokens(fn.get("arguments", ""))
    return total


def estimate_tool_tokens(schema: dict[str, Any]) -> int:
    return estimate_tokens(json.dumps(schema, ensure_ascii=False)) + 8


# ---------- 预算 ----------


@dataclass
class TokenBudget:
    """总预算按比例分给三段。tools 有硬上限（schema 是刚性开销，不能压缩只能筛）。"""

    total: int = 12_000
    system_ratio: float = 0.15
    tools_ratio: float = 0.25
    history_ratio: float = 0.60

    def __post_init__(self) -> None:
        s = self.system_ratio + self.tools_ratio + self.history_ratio
        if abs(s - 1.0) > 1e-6:
            raise ValueError(f"ratios must sum to 1.0, got {s}")

    @property
    def system(self) -> int:
        return int(self.total * self.system_ratio)

    @property
    def tools(self) -> int:
        return int(self.total * self.tools_ratio)

    @property
    def history(self) -> int:
        return int(self.total * self.history_ratio)


# ---------- 工具筛选 ----------

ToolStrategy = Literal["all", "allowlist", "tags"]


@dataclass
class ToolSelection:
    strategy: ToolStrategy | str = "all"  # all / allowlist / tags / auto
    allow: set[str] | None = None  # strategy=allowlist
    tags: set[str] | None = None  # strategy=tags
    max_tools: int | None = None  # strategy=auto：按任务相关性保留前 N 个工具
    task_hint: str = ""  # strategy=auto：任务文本（工具检索 query）


# ---------- 产出 ----------


@dataclass
class Section:
    """上下文里的一段。Inspector 展示"这段从哪来、多大、为什么保留/丢弃"。"""

    name: str  # system / tools / history.recent / history.compacted / history.dropped
    tokens: int
    count: int  # 消息条数或工具数
    action: str  # kept / truncated / merged / dropped / filtered
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class ContextBundle:
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    sections: list[Section]
    budget: TokenBudget
    total_tokens: int

    @property
    def within_budget(self) -> bool:
        return self.total_tokens <= self.budget.total

    def to_dict(self) -> dict[str, Any]:
        return {
            "messages": self.messages,
            "tools": self.tools,
            "sections": [s.__dict__ for s in self.sections],
            "budget": self.budget.__dict__,
            "total_tokens": self.total_tokens,
            "within_budget": self.within_budget,
        }

    def summary(self) -> dict[str, Any]:
        """进事件用的精简版：不带 messages/tools 正文。"""
        return {
            "total_tokens": self.total_tokens,
            "within_budget": self.within_budget,
            "message_count": len(self.messages),
            "tool_count": len(self.tools),
            "tool_names": [t["name"] for t in self.tools],
            "sections": [
                {"name": s.name, "tokens": s.tokens, "count": s.count, "action": s.action} for s in self.sections
            ],
        }


# ---------- 压缩 ----------


def truncate_tool_result(content: str, max_chars: int = 200) -> str:
    """tool 消息的 content 截断：保留前 max_chars，标注原长度。"""
    if len(content) <= max_chars:
        return content
    return f"{content[:max_chars]}…[truncated, {len(content)} chars]"


def compact_tool_message(msg: dict[str, Any], max_chars: int = 80) -> dict[str, Any]:
    """更激进：tool 结果只留一行摘要。"""
    content = msg.get("content") or ""
    try:
        data = json.loads(content)
        if isinstance(data, dict) and "error" in data:
            brief = f"[error: {str(data['error'])[:max_chars]}]"
        elif isinstance(data, dict) and "result" in data:
            r = json.dumps(data["result"], ensure_ascii=False, default=str)
            brief = f"[result: {r[:max_chars]}{'…' if len(r) > max_chars else ''}]"
        else:
            brief = f"[{content[:max_chars]}]"
    except (ValueError, TypeError):
        brief = f"[{content[:max_chars]}]"
    out = dict(msg)
    out["content"] = brief
    return out


# ---------- 规划器 ----------


@dataclass
class ContextPlanner:
    """组装上下文。带 LRU 缓存：相同 (messages 尾部, 工具集, 预算) 直接复用上次结果。"""

    budget: TokenBudget = field(default_factory=TokenBudget)
    keep_recent: int = 6  # 最近 N 条消息原样保留（含本轮 user）
    truncate_chars: int = 200
    compact_chars: int = 80
    cache_size: int = 32

    def __post_init__(self) -> None:
        from collections import OrderedDict

        self._cache: OrderedDict[tuple, ContextBundle] = OrderedDict()

    def assemble(
        self,
        messages: list[dict[str, Any]],
        registry: ToolRegistry,
        selection: ToolSelection | None = None,
    ) -> ContextBundle:
        cache_key = (
            self.budget.total,
            self.keep_recent,
            len(messages),
            json.dumps(messages[-2:], ensure_ascii=False, default=str)[:2000],
            json.dumps(selection.__dict__ if selection else {}, sort_keys=True, default=str),
            tuple(registry.names()),
        )
        cached = self._cache.get(cache_key)
        if cached is not None:
            self._cache.move_to_end(cache_key)
            return cached
        bundle = self._assemble(messages, registry, selection)
        self._cache[cache_key] = bundle
        if len(self._cache) > self.cache_size:
            self._cache.popitem(last=False)
        return bundle

    def _assemble(
        self,
        messages: list[dict[str, Any]],
        registry: ToolRegistry,
        selection: ToolSelection | None = None,
    ) -> ContextBundle:
        sections: list[Section] = []
        selection = selection or ToolSelection()

        # --- system ---
        system_msgs = [m for m in messages if m.get("role") == "system"]
        rest = [m for m in messages if m.get("role") != "system"]
        sys_tokens = sum(estimate_message_tokens(m) for m in system_msgs)
        sections.append(Section("system", sys_tokens, len(system_msgs), "kept"))

        # --- tools ---
        all_schemas = registry.schemas()
        tool_names = self._select_tools(registry, selection)
        tools = [s for s in all_schemas if s["name"] in tool_names]
        tool_tokens = sum(estimate_tool_tokens(s) for s in tools)
        dropped_tools = [s["name"] for s in all_schemas if s["name"] not in tool_names]
        # 工具超预算：按 schema 体积从小到大保留（小工具信息密度高）
        if tool_tokens > self.budget.tools and tools:
            kept: list[dict[str, Any]] = []
            acc = 0
            for s in sorted(tools, key=estimate_tool_tokens):
                t = estimate_tool_tokens(s)
                if acc + t > self.budget.tools:
                    dropped_tools.append(s["name"])
                    continue
                acc += t
                kept.append(s)
            tools = [s for s in tools if s["name"] in {k["name"] for k in kept}]
            tool_tokens = acc
        sections.append(
            Section(
                "tools",
                tool_tokens,
                len(tools),
                "kept" if not dropped_tools else "filtered",
                {"dropped": sorted(dropped_tools), "strategy": selection.strategy},
            )
        )

        # --- history ---
        history_tokens = sum(estimate_message_tokens(m) for m in rest)
        if history_tokens <= self.budget.history:
            history = rest
            sections.append(Section("history.recent", history_tokens, len(rest), "kept"))
        else:
            history, sections_hist = self._compress_history(rest, history_tokens)
            sections.extend(sections_hist)

        final = system_msgs + history
        total = sys_tokens + tool_tokens + sum(estimate_message_tokens(m) for m in history)
        return ContextBundle(messages=final, tools=tools, sections=sections, budget=self.budget, total_tokens=total)

    def _select_tools(self, registry: ToolRegistry, sel: ToolSelection) -> set[str]:
        names = set(registry.names())
        if sel.strategy == "allowlist":
            return names & (sel.allow or set())
        if sel.strategy == "tags" and sel.tags:
            return {n for n in names if registry.find(n) and (registry.find(n).tags & sel.tags)}
        if sel.strategy == "auto" and registry.names():
            # Tool Retrieval：BM25 按任务文本与工具描述的相关性排序，保留 top N
            from app.rag.bm25 import BM25Index

            idx = BM25Index()
            desc = {}
            for n in names:
                t = registry.find(n)
                desc[n] = f"{t.name} {t.description} {' '.join(sorted(t.tags))}"
                idx.add(n, desc[n])
            query = sel.task_hint or ""
            scored = idx.search(query, top_k=sel.max_tools or 8)
            if not scored:  # 空任务 → 全部（退化为 all）
                return names
            return {k for k, _ in scored}
        return names

    def _compress_history(self, rest: list[dict[str, Any]], tokens: int) -> tuple[list[dict[str, Any]], list[Section]]:
        """三级压缩：保留最近 keep_recent → 中间的 tool 结果截断 → 更早的合并成一条摘要。

        必须成对保留 assistant(tool_calls) + tool(tool_call_id)，否则 API 报错。
        """
        sections: list[Section] = []
        recent = rest[-self.keep_recent :] if self.keep_recent > 0 else []
        older = rest[: len(rest) - len(recent)]

        # 找到 older 里最后一个完整轮次的边界（不能把 assistant 和它的 tool 结果切开）
        older = self._trim_to_turn_boundary(older)
        recent = rest[len(older) :]

        # 旧轮次：tool 结果 compact，assistant 保留
        compacted = [compact_tool_message(m, self.compact_chars) if m.get("role") == "tool" else m for m in older]
        comp_tokens = sum(estimate_message_tokens(m) for m in compacted)
        rec_tokens = sum(estimate_message_tokens(m) for m in recent)

        if comp_tokens + rec_tokens <= self.budget.history:
            sections.append(
                Section(
                    "history.compacted",
                    comp_tokens,
                    len(compacted),
                    "compacted",
                    {"tool_results": sum(1 for m in compacted if m.get("role") == "tool")},
                )
            )
            sections.append(Section("history.recent", rec_tokens, len(recent), "kept"))
            return compacted + recent, sections

        # 还超：旧的合并成一条 system 摘要
        n_turns = sum(1 for m in compacted if m.get("role") == "user")
        n_tools = sum(1 for m in compacted if m.get("role") == "tool")
        n_errors = sum(1 for m in compacted if m.get("role") == "tool" and '"error"' in (m.get("content") or ""))
        summary = {
            "role": "system",
            "content": f"[earlier history merged: {n_turns} user turns, {n_tools} tool results ({n_errors} errors)]",
        }
        sum_tokens = estimate_message_tokens(summary)
        if sum_tokens + rec_tokens <= self.budget.history:
            sections.append(
                Section(
                    "history.merged",
                    sum_tokens,
                    1,
                    "merged",
                    {"from_messages": len(compacted), "tool_results": n_tools, "errors": n_errors},
                )
            )
            sections.append(Section("history.recent", rec_tokens, len(recent), "kept"))
            return [summary] + recent, sections

        # 最近几条本身就超预算：截断最近轮次里的 tool 结果
        truncated = [
            dict(m, content=truncate_tool_result(m.get("content") or "", self.truncate_chars))
            if m.get("role") == "tool"
            else m
            for m in recent
        ]
        tr_tokens = sum(estimate_message_tokens(m) for m in truncated)
        sections.append(Section("history.merged", sum_tokens, 1, "dropped", {"from_messages": len(compacted)}))
        sections.append(
            Section("history.recent", tr_tokens, len(truncated), "truncated", {"max_chars": self.truncate_chars})
        )
        return truncated, sections

    @staticmethod
    def _trim_to_turn_boundary(older: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """去掉末尾不完整的轮次（assistant 有 tool_calls 但 tool 结果不全，或只剩 tool）。"""
        end = len(older)
        while end > 0:
            last = older[end - 1]
            if last.get("role") == "tool":
                # 向前找到对应的 assistant，看它的 tool_calls 是否都在 older[:end] 里
                j = end - 1
                while j > 0 and older[j].get("role") == "tool":
                    j -= 1
                if j >= 0 and older[j].get("role") == "assistant" and older[j].get("tool_calls"):
                    need = {tc["id"] for tc in older[j]["tool_calls"]}
                    have = {m.get("tool_call_id") for m in older[j + 1 : end]}
                    if need == have:
                        break  # 边界完整
                end = j  # 切到这个 assistant 之前
                continue
            break
        return older[:end]
