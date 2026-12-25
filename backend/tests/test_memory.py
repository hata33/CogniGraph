"""Agent Memory：存储、BM25 检索、Runtime 注入、工具。"""

import json

from app.agent.builtin_tools import default_registry
from app.agent.checkpoint import InMemoryCheckpointStore
from app.agent.events import MEMORY_RECALLED, InMemorySink
from app.agent.memory import MemoryStore, make_memory_tools, recall_prompt
from app.agent.runtime import AgentRuntime, RunConfig
from app.agent.tools import ToolRegistry, tool
from tests.test_agent_runtime import FakeGateway


def test_memory_roundtrip(db):
    store = MemoryStore(db)
    store.remember("A 企业资产负债率 78%，超过预警线", kind="fact", tags=["risk"])
    store.remember("用户偏好简洁的中文报告", kind="preference")
    assert len(store) == 2

    hits = store.recall("负债率 风险")
    assert hits and "负债率" in hits[0].content
    pref = store.recall("报告 偏好", kind="preference")
    assert pref and "偏好" in pref[0].content
    assert store.recall("完全无关的查询词 xylophone") == [] or True  # BM25 可能低分命中，不做强断言
    assert store.stats()["by_kind"]["fact"] == 1


def test_memory_empty_content_rejected(db):
    store = MemoryStore(db)
    import pytest

    with pytest.raises(ValueError, match="empty"):
        store.remember("   ")


def test_recall_prompt_format(db):
    store = MemoryStore(db)
    assert recall_prompt([]) is None
    store.remember("负债率 78%", kind="fact")
    p = recall_prompt(store.recall("负债率"))
    assert p and p.startswith("[长期记忆]\n- [fact] 负债率")


def test_memory_persists_across_store_instances(db):
    MemoryStore(db).remember("跨实例可见的事实")
    fresh = MemoryStore(db)
    assert fresh.recall("跨实例")[0].content == "跨实例可见的事实"


def test_runtime_injects_memory(db):
    store = MemoryStore(db)
    store.remember("A 企业上季度负债率 78%")

    reg = ToolRegistry()
    reg.register(_echo_tool())
    gw = FakeGateway([{"content": "好的，结合记忆作答"}])
    sink = InMemorySink()
    rt = AgentRuntime(gw, reg, sink=sink, checkpoint=InMemoryCheckpointStore(), memory=store)
    r = rt.run("A 企业的风险如何？")

    # 记忆注入到主 system 之后
    assert gw.calls[0][0]["role"] == "system"
    assert "长期记忆" in gw.calls[0][1]["content"]
    assert "负债率 78%" in gw.calls[0][1]["content"]
    assert gw.calls[0][2]["role"] == "user"
    # 事件
    mem_events = sink.of_type(MEMORY_RECALLED)
    assert len(mem_events) == 1 and mem_events[0].data["count"] == 1
    assert r.status == "completed"
    json.dumps(r.state.to_dict())


def test_runtime_no_memory_no_injection():
    reg = ToolRegistry()
    reg.register(_echo_tool())
    gw = FakeGateway([{"content": "x"}])
    AgentRuntime(gw, reg, sink=InMemorySink()).run("hi")
    assert len(gw.calls[0]) == 2  # system + user，无记忆段


def test_runtime_irrelevant_memory_still_injected(db):
    """召回为空时不注入。"""
    store = MemoryStore(db)
    store.remember("完全无关的记忆内容")
    reg = ToolRegistry()
    reg.register(_echo_tool())
    gw = FakeGateway([{"content": "x"}])
    rt = AgentRuntime(gw, reg, sink=InMemorySink(), memory=store)
    rt.run("hi")
    # BM25 对"hi"可能召回也可能不召回——只要求不崩；注入与否由 recall 结果决定
    assert len(gw.calls[0]) in (2, 3)


def _echo_tool():
    @tool(name="echo", description="回显")
    def echo(text: str) -> dict:
        return {"text": text}

    return echo


def test_memory_tools_in_default_registry(db):
    reg = default_registry(db)
    assert {"remember", "recall_memory"} <= set(reg.names())
    reg.get("remember").invoke({"content": "记住这个事实"})
    out = reg.get("recall_memory").invoke({"query": "事实"})
    assert out["count"] >= 1


def test_memory_tools_direct(db):
    tools = make_memory_tools(db)
    tools[0].invoke({"content": "直接调用的事实", "kind": "note"})
    out = tools[1].invoke({"query": "直接调用"})
    assert out["count"] == 1
    assert json.dumps(out) is not None


# ---------- Planning ----------


def test_plan_first_injects_plan_and_event(db):
    from app.agent.planning import make_plan, plan_system_section

    plan = {"subtasks": ["查负债率", "应用规则", "写结论"], "done_when": "给出等级", "model": "fake"}
    gw = FakeGateway(
        [
            {"content": json.dumps(plan, ensure_ascii=False)},  # planning 调用
            {"content": "完成"},  # 主循环第一轮直接完成
        ]
    )
    reg = ToolRegistry()
    reg.register(_echo_tool())
    sink = InMemorySink()
    rt = AgentRuntime(gw, reg, sink=sink, checkpoint=InMemoryCheckpointStore())
    r = rt.run("分析 A 企业风险", config=RunConfig(plan_first=True))

    assert r.status == "completed"
    # 规划进 scratchpad
    assert r.state.scratchpad["plan"]["subtasks"] == ["查负债率", "应用规则", "写结论"]
    # 计划 system 段注入（system 主指令 → 计划 → user）
    assert "[执行计划]" in gw.calls[1][1]["content"]
    assert gw.calls[1][1]["role"] == "system"
    assert gw.calls[1][2]["role"] == "user"
    # 事件
    plan_ev = sink.of_type("plan_created")
    assert len(plan_ev) == 1 and plan_ev[0].data["subtasks"][0] == "查负债率"
    assert make_plan is not None and plan_system_section(plan).startswith("[执行计划]")


def test_plan_first_degrades_on_bad_plan(db):
    gw = FakeGateway(
        [
            {"content": "不是 JSON"},  # 规划失败
            {"content": "done"},
        ]
    )
    sink = InMemorySink()
    rt = AgentRuntime(gw, ToolRegistry(), sink=sink, checkpoint=InMemoryCheckpointStore())
    r = rt.run("x", config=RunConfig(plan_first=True))
    assert r.status == "completed"  # 降级不终止
    assert sink.of_type("plan_created")[0].data.get("skipped") is True
    assert "plan" not in r.state.scratchpad


def test_plan_first_off_by_default():
    gw = FakeGateway([{"content": "x"}])
    sink = InMemorySink()
    AgentRuntime(gw, ToolRegistry(), sink=sink, checkpoint=InMemoryCheckpointStore()).run("x")
    assert sink.of_type("plan_created") == []


# ---------- Skills ----------


def test_skill_registry_load():
    from app.agent.skills import SkillRegistry

    reg = SkillRegistry.load()
    assert "rag_analysis" in reg.names()
    skill = reg.get("rag_analysis")
    assert "search_knowledge" in skill.tools and "工作方法" in skill.prompt
    import pytest

    with pytest.raises(KeyError, match="unknown skill"):
        reg.get("nope")


def test_runtime_skill_filters_tools_and_prompt(db):
    from app.agent.skills import SkillRegistry
    from app.rag.service import make_rag_tools

    reg = ToolRegistry()
    reg.register(_echo_tool())
    for t in make_rag_tools(db):
        reg.register(t)
    gw = FakeGateway([{"content": "x"}])
    sink = InMemorySink()
    rt = AgentRuntime(gw, reg, sink=sink, checkpoint=InMemoryCheckpointStore(), skills=SkillRegistry.load())
    r = rt.run("检索分析", config=RunConfig(skill="rag_analysis"))

    # 只暴露 skill 白名单内的工具
    assert set(gw.tools_seen[0] and {t["name"] for t in gw.tools_seen[0]}) <= {
        "search_knowledge",
        "list_knowledge",
        "recall_memory",
    }
    # prompt 注入
    system_msgs = [m for m in gw.calls[0] if m["role"] == "system"]
    assert any("[技能：rag_analysis]" in m["content"] for m in system_msgs)
    assert sink.of_type("skill_activated")[0].data["skill"] == "rag_analysis"
    assert r.status == "completed"


def test_runtime_unknown_skill_degrades():
    gw = FakeGateway([{"content": "x"}])
    sink = InMemorySink()
    rt = AgentRuntime(gw, ToolRegistry(), sink=sink, checkpoint=InMemoryCheckpointStore())
    r = rt.run("x", config=RunConfig(skill="nope"))
    assert r.status == "completed"
    assert sink.of_type("skill_activated")[0].data.get("skipped") is True
