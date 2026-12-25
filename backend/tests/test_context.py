"""Context Engine：token 估算、预算、工具筛选、历史压缩、与 Runtime 集成。"""

import json

import pytest

from app.agent.checkpoint import InMemoryCheckpointStore
from app.agent.context import (
    ContextPlanner,
    TokenBudget,
    ToolSelection,
    compact_tool_message,
    estimate_message_tokens,
    estimate_tokens,
    truncate_tool_result,
)
from app.agent.events import CONTEXT_ASSEMBLED, InMemorySink
from app.agent.runtime import AgentRuntime, RunConfig
from app.agent.tools import ToolRegistry, tool
from tests.test_agent_runtime import FakeGateway, call

# ---------- token 估算 ----------


def test_estimate_tokens_cjk_vs_latin():
    assert estimate_tokens("") == 0
    assert estimate_tokens("中文") == 2
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcdef") == 2  # 6/4 向上取整
    assert estimate_tokens("中文abcd") == 3  # 2 + 1


def test_estimate_message_tokens_includes_tool_calls():
    m = {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": "c1", "function": {"name": "echo", "arguments": '{"text": "hi"}'}}],
    }
    t = estimate_message_tokens(m)
    assert t > 4
    assert estimate_message_tokens({"role": "user", "content": "x"}) == 5


def test_budget_ratios_must_sum_to_one():
    with pytest.raises(ValueError):
        TokenBudget(system_ratio=0.5)
    b = TokenBudget(total=10_000)
    assert b.system + b.tools + b.history == 10_000


# ---------- 工具筛选 ----------


@pytest.fixture
def registry():
    reg = ToolRegistry()

    @tool(name="math", description="四则运算与表达式计算", tags=["math"])
    def math_(expression: str) -> dict:
        """算。

        :param expression: 表达式
        """
        return {}

    @tool(name="search", description="在知识库中检索文档片段", tags=["rag", "knowledge"])
    def search(q: str) -> dict:
        """搜。

        :param q: 查询
        """
        return {}

    @tool(name="mail", description="发送邮件通知", tags=["side_effect"])
    def mail(to: str) -> dict:
        """发。

        :param to: 收件人
        """
        return {}

    for t in (math_, search, mail):
        reg.register(t)
    return reg


def test_tool_selection_all(registry):
    b = ContextPlanner().assemble([{"role": "user", "content": "hi"}], registry)
    assert [t["name"] for t in b.tools] == ["mail", "math", "search"]


def test_tool_selection_allowlist_and_tags(registry):
    b = ContextPlanner().assemble([], registry, ToolSelection(strategy="allowlist", allow={"math", "nope"}))
    assert [t["name"] for t in b.tools] == ["math"]
    assert b.sections[1].action == "filtered" and b.sections[1].detail["dropped"] == ["mail", "search"]

    b = ContextPlanner().assemble([], registry, ToolSelection(strategy="tags", tags={"knowledge"}))
    assert [t["name"] for t in b.tools] == ["search"]

    b = ContextPlanner().assemble([], registry, ToolSelection(strategy="tags", tags={"math", "rag"}))
    assert [t["name"] for t in b.tools] == ["math", "search"]


def test_tools_over_budget_keep_smallest(registry):
    planner = ContextPlanner(budget=TokenBudget(total=300))  # tools 段只有 75
    b = planner.assemble([], registry)
    assert b.sections[1].action == "filtered"
    assert len(b.tools) < 3
    assert b.sections[1].tokens <= 75


# ---------- 历史压缩 ----------


def _turn(i, result_len=50):
    return [
        {"role": "user", "content": f"问题{i}"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{"id": f"c{i}", "type": "function", "function": {"name": "echo", "arguments": "{}"}}],
        },
        {
            "role": "tool",
            "tool_call_id": f"c{i}",
            "content": json.dumps({"ok": True, "result": {"data": "x" * result_len}}),
        },
        {"role": "assistant", "content": f"回答{i}"},
    ]


def test_history_kept_when_within_budget(registry):
    msgs = [{"role": "system", "content": "sys"}] + _turn(1) + [{"role": "user", "content": "现在"}]
    b = ContextPlanner().assemble(msgs, registry)
    assert b.messages == msgs
    assert [s.name for s in b.sections] == ["system", "tools", "history.recent"]
    assert b.sections[2].action == "kept"


def test_history_compacts_old_tool_results(registry):
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(6):
        msgs += _turn(i, result_len=800)
    msgs += [{"role": "user", "content": "现在"}]
    planner = ContextPlanner(budget=TokenBudget(total=2000), keep_recent=6)
    b = planner.assemble(msgs, registry)
    names = [s.name for s in b.sections]
    assert "history.compacted" in names and "history.recent" in names
    comp = next(s for s in b.sections if s.name == "history.compacted")
    assert comp.action == "compacted" and comp.detail["tool_results"] > 0
    # 压缩段里的 tool 消息变短了；最近段的原样保留
    n_compact = comp.count
    tool_msgs_compact = [m for m in b.messages[1 : 1 + n_compact] if m.get("role") == "tool"]
    assert tool_msgs_compact and all(len(m["content"]) < 150 for m in tool_msgs_compact)
    tool_msgs_recent = [m for m in b.messages[1 + n_compact :] if m.get("role") == "tool"]
    assert all(len(m["content"]) >= 150 for m in tool_msgs_recent)
    assert b.total_tokens <= b.budget.total
    # 最近 6 条原样
    assert b.messages[-6:] == msgs[-6:]


def test_history_merges_when_compact_not_enough(registry):
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(10):
        msgs += _turn(i, result_len=2000)
    msgs += [{"role": "user", "content": "现在"}]
    planner = ContextPlanner(budget=TokenBudget(total=1500), keep_recent=6)
    b = planner.assemble(msgs, registry)
    names = [s.name for s in b.sections]
    assert "history.merged" in names
    merged = next(s for s in b.sections if s.name == "history.merged")
    assert merged.action == "merged" and 8 <= merged.detail["tool_results"] <= 10 and merged.detail["errors"] == 0
    summary = [m for m in b.messages if m.get("role") == "system"][1]
    assert "user turns" in summary["content"] and "tool results" in summary["content"]
    assert b.total_tokens <= b.budget.total


def test_history_truncates_when_even_recent_too_big(registry):
    msgs = [{"role": "system", "content": "sys"}] + _turn(1, result_len=5000) + [{"role": "user", "content": "现在"}]
    planner = ContextPlanner(budget=TokenBudget(total=600), keep_recent=10)
    b = planner.assemble(msgs, registry)
    rec = next(s for s in b.sections if s.name == "history.recent")
    assert rec.action == "truncated"
    tool_msgs = [m for m in b.messages if m.get("role") == "tool"]
    assert "truncated" in tool_msgs[0]["content"]


def test_compaction_preserves_tool_call_pairing(registry):
    """压缩后 assistant(tool_calls) 和它的 tool 结果必须成对，否则 API 报错。"""
    msgs = [{"role": "system", "content": "sys"}]
    for i in range(8):
        msgs += _turn(i, result_len=1500)
    msgs += [{"role": "user", "content": "现在"}]
    planner = ContextPlanner(budget=TokenBudget(total=2500), keep_recent=5)  # 故意切在 tool 中间
    b = planner.assemble(msgs, registry)
    pending: set[str] = set()
    for m in b.messages:
        if m.get("tool_calls"):
            pending |= {tc["id"] for tc in m["tool_calls"]}
        elif m.get("role") == "tool":
            assert m["tool_call_id"] in pending, "tool result without its assistant"
            pending.discard(m["tool_call_id"])
    assert not pending, "assistant with tool_calls but results missing"


def test_helpers():
    assert truncate_tool_result("x" * 10, 5) == "xxxxx…[truncated, 10 chars]"
    assert truncate_tool_result("short", 50) == "short"
    assert compact_tool_message({"role": "tool", "content": '{"error": "boom"}'})["content"] == "[error: boom]"
    assert compact_tool_message({"role": "tool", "content": "not json"})["content"] == "[not json]"
    assert compact_tool_message({"role": "tool", "content": '{"ok": true, "result": 42}'})["content"] == "[result: 42]"


# ---------- 与 Runtime 集成 ----------


def test_runtime_emits_context_assembled_and_snapshots(registry):
    gw = FakeGateway([{"tool_calls": [call("c1", "math", expression="1+1")]}, {"content": "2"}])
    sink = InMemorySink()
    rt = AgentRuntime(gw, registry, sink=sink, checkpoint=InMemoryCheckpointStore())
    r = rt.run("算", config=RunConfig(tool_tags={"math"}))
    assert r.status == "completed"
    ctx_events = sink.of_type(CONTEXT_ASSEMBLED)
    assert len(ctx_events) == 2
    assert ctx_events[0].data["tool_names"] == ["math"]  # 只给了 math 标签的工具
    assert ctx_events[0].data["sections"][1]["action"] == "filtered"
    assert ctx_events[0].iteration == 1 and ctx_events[0].parent == "iteration:1"
    # 模型实际收到的 tools 就是 bundle.tools
    assert [t["name"] for t in gw.tools_seen[0]] == ["math"]
    # 模型实际收到的 messages 以 system 开头
    assert gw.calls[0][0]["role"] == "system"
    # snapshot 进 state，可序列化
    assert r.state.context_snapshots["1"]["tool_names"] == ["math"]
    json.dumps(r.state.to_dict())
    # 事件顺序：llm_called → context_assembled → llm_responded
    types = sink.types()
    assert types.index("context_assembled") == types.index("llm_called") + 1


def test_runtime_context_budget_from_config(registry):
    gw = FakeGateway([{"content": "x"}])
    rt = AgentRuntime(gw, registry, sink=InMemorySink())
    rt.run("x", config=RunConfig(context_budget=3000))
    assert gw.calls  # 不崩；planner 用了 3000 预算


def test_bundle_serializable(registry):
    b = ContextPlanner().assemble([{"role": "user", "content": "hi"}], registry)
    d = b.to_dict()
    assert isinstance(json.dumps(d), str)
    assert d["within_budget"] is True
    assert set(b.summary()) == {
        "total_tokens",
        "within_budget",
        "message_count",
        "tool_count",
        "tool_names",
        "sections",
    }


# ---------- Tool Retrieval（auto 策略） ----------


def test_tool_auto_selects_relevant_subset(registry):
    from app.agent.context import ToolSelection

    b = ContextPlanner().assemble(
        [{"role": "user", "content": "检索知识库里关于负债率的资料"}],
        registry,
        ToolSelection(strategy="auto", max_tools=2, task_hint="在知识库检索"),
    )
    names = [t["name"] for t in b.tools]
    assert len(names) <= 2 and "search" in names  # 只保留 BM25 有分的工具
    assert b.sections[1].detail.get("strategy") == "auto"


def test_tool_auto_empty_hint_falls_back_to_all(registry):
    b = ContextPlanner().assemble([], registry, ToolSelection(strategy="auto", max_tools=2))
    assert len(b.tools) == 3  # 无任务提示 → 全部


# ---------- Planner 缓存 ----------


def test_planner_cache_hits(registry):
    planner = ContextPlanner()
    msgs = [{"role": "user", "content": "hi"}]
    b1 = planner.assemble(msgs, registry)
    b2 = planner.assemble(msgs, registry)
    assert b1 is b2  # 同输入复用缓存对象
    # 消息变化 → 缓存失效
    b3 = planner.assemble(msgs + [{"role": "user", "content": "再来"}], registry)
    assert b3 is not b1


def test_planner_cache_eviction(registry):
    planner = ContextPlanner(cache_size=2)
    for i in range(3):
        planner.assemble([{"role": "user", "content": f"m{i}"}], registry)
    # cache_size=2 → 最早的被逐出，重新 assemble 正常
    b = planner.assemble([{"role": "user", "content": "m0"}], registry)
    assert b.messages[-1]["content"] == "m0"


# ---------- Runtime：auto 工具 + evidence 注入 ----------


def test_runtime_tool_auto(registry):
    gw = FakeGateway([{"content": "x"}])
    rt = AgentRuntime(gw, registry, sink=InMemorySink(), checkpoint=InMemoryCheckpointStore())
    r = rt.run("检索知识库 负债率", config=RunConfig(tool_auto=True, max_tools=2))
    assert r.status == "completed"
    ctx = r.state.context_snapshots["1"]
    assert ctx["tool_count"] <= 2 and "search" in ctx["tool_names"]


def test_runtime_evidence_attached(registry):
    from app.rag.fusion import Hit

    def provider(task: str):
        return [Hit(chunk_id=1, document_id=1, filename="制度.pdf", content="负债率 78% 超标", score=0.9)]

    gw = FakeGateway([{"content": "基于证据回答"}])
    sink = InMemorySink()
    rt = AgentRuntime(gw, registry, sink=sink, checkpoint=InMemoryCheckpointStore(), evidence_provider=provider)
    r = rt.run("A 企业有什么风险")
    ev = sink.of_type("evidence_attached")
    assert len(ev) == 1 and ev[0].data["count"] == 1 and ev[0].data["sources"] == ["制度.pdf"]
    # 证据段插入 system 区
    assert gw.calls[0][1]["role"] == "system" and "检索证据" in gw.calls[0][1]["content"]


def test_runtime_evidence_provider_failure_tolerated(registry):
    def bad_provider(task):
        raise RuntimeError("rag down")

    gw = FakeGateway([{"content": "x"}])
    sink = InMemorySink()
    rt = AgentRuntime(gw, registry, sink=sink, checkpoint=InMemoryCheckpointStore(), evidence_provider=bad_provider)
    r = rt.run("x")
    assert r.status == "completed"  # 证据预取失败不影响 run
    assert sink.of_type("evidence_attached")[0].data.get("error")
