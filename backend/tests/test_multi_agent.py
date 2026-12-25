"""Multi-Agent：子任务委派（受限子 Agent、结果回传、预算隔离）。"""

import json

from app.agent.builtin_tools import default_registry
from app.agent.checkpoint import InMemoryCheckpointStore
from app.agent.events import InMemorySink
from app.agent.multi_agent import make_subagent_tools
from app.agent.runtime import AgentRuntime, RunConfig
from app.agent.tools import ToolRegistry, tool
from tests.test_agent_runtime import FakeGateway, call


def _registry_with_spawner(gateway, db=None):
    reg = ToolRegistry()

    @tool(name="echo", description="回显")
    def echo(text: str) -> dict:
        return {"text": text}

    reg.register(echo)
    for t in make_subagent_tools(None, gateway, reg):
        reg.register(t)
    return reg


def test_spawn_subtask_returns_answer():
    """父 Agent 委派 → 子 Agent 独立执行 → 答案回传。"""
    sub_gateway = FakeGateway([{"content": "子任务结论：负债率 78% 超标"}])
    reg = _registry_with_spawner(sub_gateway)
    parent_gateway = FakeGateway(
        [
            {"tool_calls": [call("c1", "spawn_subtask", task="查 A 企业负债率", subtask_prompt="你是财务分析员")]},
            {"content": "汇总完成"},
        ]
    )
    sink = InMemorySink()
    rt = AgentRuntime(parent_gateway, reg, sink=sink, checkpoint=InMemoryCheckpointStore())
    r = rt.run("汇总 A 企业风险", config=RunConfig(idempotency=False))

    assert r.status == "completed" and r.state.usage.tool_calls == 1
    # 子 Agent 的答案作为 tool result 回到父上下文
    tool_msg = next(m for m in parent_gateway.calls[1] if m.get("role") == "tool")
    payload = json.loads(tool_msg["content"])
    assert payload["result"]["answer"] == "子任务结论：负债率 78% 超标"
    assert payload["result"]["iterations"] == 1
    # 子 Agent 收到的 messages 是独立构造：system + task
    sub_msgs = sub_gateway.calls[0]
    assert sub_msgs[0]["role"] == "system" and "财务分析员" in sub_msgs[0]["content"]
    assert sub_msgs[1]["content"] == "查 A 企业负债率"


def test_subagent_tool_isolation():
    """子 Agent 工具白名单限制生效；未知 subtools 报错而不执行。"""
    sub_gateway = FakeGateway([{"content": "ok"}])
    reg = _registry_with_spawner(sub_gateway)
    spawner = reg.get("spawn_subtask")
    out = spawner.invoke({"task": "x", "subtools": ["no_such_tool"]})
    assert "unknown subtools" in out["error"]


def test_subagent_budget_limits_iterations():
    """子 Agent 达到迭代上限时返回 max_iterations，不无限跑。"""
    sub_gateway = FakeGateway([{"tool_calls": [call(f"s{i}", "echo", text=str(i))]} for i in range(20)])
    reg = _registry_with_spawner(sub_gateway)
    out = reg.get("spawn_subtask").invoke({"task": "永动任务", "subtools": ["echo"]})
    assert out["status"] == "max_iterations"
    assert out["iterations"] == 5  # SUB_MAX_ITERATIONS
    assert out["answer"] is None


def test_default_registry_has_no_spawner_without_gateway():
    """无 gateway 时委派工具不注册（避免不可用的能力暴露给模型）。"""
    reg = default_registry()
    assert "spawn_subtask" not in reg.names()


def test_subagent_events_isolated_from_parent_sink():
    """子 run 有自己的 sink（若未显式传入），父 sink 不被污染。"""
    sub_gateway = FakeGateway([{"content": "子结果"}])
    reg = _registry_with_spawner(sub_gateway)
    parent_sink = InMemorySink()
    parent_gateway = FakeGateway(
        [
            {"tool_calls": [call("c1", "spawn_subtask", task="子任务")]},
            {"content": "done"},
        ]
    )
    rt = AgentRuntime(parent_gateway, reg, sink=parent_sink, checkpoint=InMemoryCheckpointStore())
    rt.run("父任务", config=RunConfig(idempotency=False))
    # 父 sink 只有父 run 的事件（子 run 未接父 sink——事件隔离；委派树经 DB 事件按 run_id 关联）
    types = parent_sink.types()
    assert types.count("tool_called") == 1  # 只有 spawn_subtask 本身
    assert parent_sink.events[0].run_id == parent_sink.events[-1].run_id
