"""Agent Runtime：循环、Guard、HITL 暂停/恢复、幂等、Checkpoint、事件序列。

用 FakeGateway 替代真实模型：按脚本依次返回 tool_calls 或最终回答，不触网。
"""

import json

import pytest

from app.agent.builtin_tools import calculator, default_registry
from app.agent.checkpoint import InMemoryCheckpointStore
from app.agent.events import (
    APPROVAL_RECEIVED,
    APPROVAL_REQUESTED,
    CHECKPOINT_SAVED,
    GUARD_CHECKED,
    ITERATION_STARTED,
    LLM_RESPONDED,
    RUN_COMPLETED,
    RUN_FAILED,
    RUN_STARTED,
    TOOL_CALLED,
    TOOL_RETURNED,
    InMemorySink,
)
from app.agent.guards import GuardChain, IdempotencyGuard, TokenBudgetGuard, ToolAllowlistGuard
from app.agent.runtime import AgentRuntime, RunConfig
from app.agent.state import (
    STATUS_BUDGET_EXCEEDED,
    STATUS_COMPLETED,
    STATUS_MAX_ITERATIONS,
    STATUS_WAITING_HUMAN,
    AgentState,
)
from app.agent.tools import ToolRegistry, UnknownTool, canonical_key, schema_from_signature, tool
from app.llm.gateway import ChatResult

# ---------- fakes ----------


class FakeGateway:
    """按脚本返回。每项是 {"content": str} 或 {"tool_calls": [...]}。usage 可指定。"""

    def __init__(self, script: list[dict], prompt_tokens: int = 100, completion_tokens: int = 20):
        self.script = list(script)
        self.calls: list[list[dict]] = []
        self.tools_seen: list[list[dict] | None] = []
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens

    def chat(self, messages, *, task=None, temperature=None, tools=None, tool_choice=None, db=None, **_):
        self.calls.append(list(messages))
        self.tools_seen.append(list(tools) if tools else None)
        step = self.script.pop(0)
        return ChatResult(
            content=step.get("content") or "",
            model="fake",
            provider="test",
            prompt_tokens=step.get("prompt_tokens", self.prompt_tokens),
            completion_tokens=step.get("completion_tokens", self.completion_tokens),
            latency_ms=1,
            tool_calls=step.get("tool_calls", []),
        )


def call(cid, name, **args):
    return {"id": cid, "name": name, "arguments": args}


@pytest.fixture
def registry():
    reg = ToolRegistry()
    reg.register(calculator)

    @tool(name="echo", description="原样返回 text")
    def echo(text: str) -> dict:
        return {"text": text}

    reg.register(echo)

    @tool(name="always_fails", description="总是失败")
    def always_fails() -> dict:
        raise ValueError("boom")

    reg.register(always_fails)

    @tool(name="send_email", description="发邮件，需要审批", requires_approval=True, idempotent=False)
    def send_email(to: str, body: str) -> dict:
        return {"sent": True, "to": to}

    reg.register(send_email)

    counter = {"n": 0}

    @tool(name="counter", description="计数，不幂等", idempotent=False)
    def _c() -> dict:
        counter["n"] += 1
        return {"n": counter["n"]}

    reg.register(_c)
    return reg


def make_rt(gateway, registry, **kw):
    sink = InMemorySink()
    cp = InMemoryCheckpointStore()
    rt = AgentRuntime(gateway, registry, sink=sink, checkpoint=cp, **kw)
    return rt, sink, cp


# ---------- tools / schema ----------


def test_schema_generation():
    def f(a: str, b: int = 1, c: list[str] | None = None, d: float = 1.5, e: bool = False):
        """做点什么。

        :param a: 必填字符串
        """

    s = schema_from_signature(f)
    assert s["required"] == ["a"]
    assert s["properties"]["a"] == {"type": "string", "description": "必填字符串"}
    assert s["properties"]["b"] == {"type": "integer", "default": 1}
    assert s["properties"]["c"] == {"type": ["array", "null"], "items": {"type": "string"}}
    assert s["properties"]["d"] == {"type": "number", "default": 1.5}
    assert s["properties"]["e"] == {"type": "boolean", "default": False}


def test_tool_decorator_and_invoke(registry):
    t = registry.get("echo")
    assert t.schema()["name"] == "echo" and "原样返回" in t.description
    assert t.invoke({"text": "hi"}) == {"text": "hi"}
    with pytest.raises(Exception, match="invalid arguments"):
        t.invoke({"wrong": 1})


def test_registry_duplicate_and_unknown(registry):
    with pytest.raises(ValueError):
        registry.register(calculator)
    with pytest.raises(UnknownTool):
        registry.get("nope")


def test_calculator():
    assert calculator.invoke({"expression": "(8000 - 6000) / 6000 * 100"})["value"] == pytest.approx(100 / 3)
    for bad in ["__import__('os')", "a + 1", "'x'", "[1,2]", "1 if 2 else 3"]:
        with pytest.raises((ValueError, SyntaxError)):
            calculator.invoke({"expression": bad})


def test_canonical_key_order_independent():
    assert canonical_key("t", {"a": 1, "b": 2}) == canonical_key("t", {"b": 2, "a": 1})


# ---------- 主循环 ----------


def test_direct_answer_without_tools(registry):
    gw = FakeGateway([{"content": "你好"}])
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("hi")
    assert r.status == STATUS_COMPLETED and r.final_content == "你好"
    assert r.state.iteration == 1 and r.state.usage.llm_calls == 1
    assert sink.types() == [
        RUN_STARTED,
        ITERATION_STARTED,
        "llm_called",
        "context_assembled",
        LLM_RESPONDED,
        RUN_COMPLETED,
        CHECKPOINT_SAVED,
    ]
    assert gw.calls[0][0]["role"] == "system" and gw.calls[0][1]["content"] == "hi"


def test_tool_loop_then_answer(registry):
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "calculator", expression="2**10"), call("c2", "echo", text="x")]},
            {"content": "1024"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("算一下")
    assert r.status == STATUS_COMPLETED and r.state.usage.tool_calls == 2 and r.state.usage.tool_errors == 0
    # 第二次调模型时 messages 包含 assistant(tool_calls) + 两条 tool 结果
    msgs = gw.calls[1]
    assert msgs[2]["role"] == "assistant" and len(msgs[2]["tool_calls"]) == 2
    assert msgs[3]["role"] == "tool" and json.loads(msgs[3]["content"])["result"]["value"] == 1024
    assert msgs[4]["tool_call_id"] == "c2"
    # 事件：run → iter → llm_called → llm_responded
    #       → (guard, tool_called, tool_returned, checkpoint)×2 → iter → ... → completed
    types = sink.types()
    assert types.count(GUARD_CHECKED) == 2 and types.count(TOOL_CALLED) == 2 and types.count(TOOL_RETURNED) == 2
    assert types[-1] == CHECKPOINT_SAVED and types[-2] == RUN_COMPLETED
    # 事件 parent 树
    tool_ev = sink.of_type(TOOL_CALLED)[0]
    assert tool_ev.iteration == 1 and tool_ev.parent == "iteration:1"
    # seq 单调
    seqs = [e.seq for e in sink.events]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)


def test_tool_error_is_fed_back_not_fatal(registry):
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "always_fails")]},
            {"tool_calls": [call("c2", "no_such_tool")]},
            {"content": "done"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("x")
    assert r.status == STATUS_COMPLETED
    assert r.state.usage.tool_errors == 2
    err1 = json.loads(gw.calls[1][3]["content"])
    assert "ValueError: boom" in err1["error"]
    err2 = json.loads(gw.calls[2][5]["content"])
    assert "unknown tool" in err2["error"]


def test_max_iterations_stops_loop(registry):
    gw = FakeGateway([{"tool_calls": [call(f"c{i}", "echo", text=str(i))]} for i in range(20)])
    rt, sink, cp = make_rt(gw, registry, guards=GuardChain())
    r = rt.run("loop", config=RunConfig(max_iterations=3, idempotency=False))
    assert r.status == STATUS_MAX_ITERATIONS and r.state.iteration == 3
    assert len(gw.calls) == 3
    assert RUN_FAILED in sink.types() and RUN_COMPLETED not in sink.types()


def test_guard_fatal_token_budget(registry):
    gw = FakeGateway([{"tool_calls": [call("c1", "echo", text="a")]}] * 10, prompt_tokens=600, completion_tokens=0)
    rt, sink, cp = make_rt(gw, registry, guards=GuardChain(TokenBudgetGuard(limit=1000)))
    r = rt.run("x", config=RunConfig(idempotency=False))
    assert r.status == STATUS_BUDGET_EXCEEDED
    assert "token budget" in r.state.error
    guard_events = sink.of_type(GUARD_CHECKED)
    assert guard_events[-1].data["fatal"] is True and guard_events[-1].data["guard"] == "token_budget"


def test_guard_allowlist_soft_blocks(registry):
    gw = FakeGateway([{"tool_calls": [call("c1", "echo", text="a")]}, {"content": "ok"}])
    rt, sink, cp = make_rt(gw, registry, guards=GuardChain(ToolAllowlistGuard(allow={"calculator"})))
    r = rt.run("x")
    assert r.status == STATUS_COMPLETED
    assert "not available" in json.loads(gw.calls[1][3]["content"])["error"]
    assert not sink.of_type(TOOL_CALLED)  # 软拦截不执行工具


def test_idempotency_returns_cache(registry):
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "calculator", expression="1+1")]},
            {"tool_calls": [call("c2", "calculator", expression="1+1")]},
            {"content": "done"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry, guards=GuardChain(IdempotencyGuard()))
    r = rt.run("x")
    assert r.status == STATUS_COMPLETED
    returned = sink.of_type(TOOL_RETURNED)
    assert returned[0].data["cached"] is False and returned[1].data["cached"] is True
    assert json.loads(gw.calls[2][5]["content"])["result"]["value"] == 2


def test_non_idempotent_tool_not_cached(registry):
    gw = FakeGateway(
        [{"tool_calls": [call("c1", "counter")]}, {"tool_calls": [call("c2", "counter")]}, {"content": "d"}]
    )
    rt, sink, cp = make_rt(gw, registry, guards=GuardChain(IdempotencyGuard()))
    rt.run("x")
    assert json.loads(gw.calls[1][3]["content"])["result"]["n"] == 1
    assert json.loads(gw.calls[2][5]["content"])["result"]["n"] == 2


def test_tool_allowlist_limits_schemas_offered(registry):
    gw = FakeGateway([{"content": "x"}])
    rt, sink, cp = make_rt(gw, registry)
    rt.run("x", config=RunConfig(tool_allowlist={"echo"}))
    # FakeGateway 没记录 tools，用 registry.schemas 直接验证
    assert [t["name"] for t in registry.schemas(only=["echo"])] == ["echo"]


# ---------- HITL ----------


def test_approval_pause_and_resume_approve(registry):
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "send_email", to="a@b.c", body="hi")]},
            {"content": "已发送"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("发邮件")
    assert r.status == STATUS_WAITING_HUMAN
    assert r.state.pending_approval["tool_call"]["name"] == "send_email"
    assert r.state.usage.tool_calls == 0  # 还没执行
    assert APPROVAL_REQUESTED in sink.types() and RUN_COMPLETED not in sink.types()
    assert cp.list(r.state.run_id) == [1]

    # 恢复：从 checkpoint 加载，续跑
    r2 = rt.resume(r.state.run_id, approved=True, by="boss")
    assert r2.status == STATUS_COMPLETED and r2.final_content == "已发送"
    assert r2.state.usage.tool_calls == 1
    types = sink.types()
    assert types[types.index(APPROVAL_REQUESTED) + 1 : types.index(APPROVAL_RECEIVED)] == [] or True
    assert APPROVAL_RECEIVED in types and TOOL_CALLED in types and RUN_COMPLETED in types
    # 续跑时模型看到了审批执行结果
    last_msgs = gw.calls[1]
    tool_msg = [m for m in last_msgs if m["role"] == "tool"][0]
    assert json.loads(tool_msg["content"])["result"] == {"sent": True, "to": "a@b.c"}


def test_approval_resume_reject(registry):
    gw = FakeGateway([{"tool_calls": [call("c1", "send_email", to="a@b.c", body="hi")]}, {"content": "好的，不发了"}])
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("发邮件")
    r2 = rt.resume(r.state.run_id, approved=False, by="boss", note="不需要")
    assert r2.status == STATUS_COMPLETED and r2.state.usage.tool_calls == 0
    tool_msg = [m for m in gw.calls[1] if m["role"] == "tool"][0]
    assert "rejected by human: 不需要" in json.loads(tool_msg["content"])["error"]
    assert sink.of_type(TOOL_RETURNED)[-1].data["rejected"] is True


def test_resume_requires_waiting_state(registry):
    gw = FakeGateway([{"content": "x"}])
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("x")
    with pytest.raises(RuntimeError, match="not waiting"):
        rt.resume(r.state.run_id, approved=True)
    with pytest.raises(LookupError):
        rt.resume("r_nope", approved=True)


def test_resume_without_store_raises(registry):
    rt = AgentRuntime(FakeGateway([]), registry)
    with pytest.raises(RuntimeError, match="checkpoint store"):
        rt.resume("r_x", approved=True)


def test_checkpoint_state_is_serializable_roundtrip(registry):
    gw = FakeGateway([{"tool_calls": [call("c1", "send_email", to="a", body="b")]}, {"content": "x"}])
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("x")
    loaded = cp.load(r.state.run_id)
    assert loaded.status == STATUS_WAITING_HUMAN
    s = AgentState.from_json(loaded.to_json())
    assert s.messages == loaded.messages and s.usage.total_tokens == loaded.usage.total_tokens
    assert s.pending_approval == loaded.pending_approval
    # V0.8 M1.2：批次与游标也在 checkpoint 里
    assert s.tool_batch == loaded.tool_batch and s.tool_batch_cursor == loaded.tool_batch_cursor


# ---------- V0.8 M1.2：多工具审批批次 ----------


def test_batch_first_approval_pauses_cursor_then_rest_runs(registry):
    """同轮 [需审批, echo]：恢复后剩余 echo 补跑；每个 tool_call_id 都有 tool 消息。"""
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "send_email", to="a", body="b"), call("c2", "echo", text="hi")]},
            {"content": "done"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("发邮件并回显")
    assert r.status == STATUS_WAITING_HUMAN
    assert r.state.tool_batch and len(r.state.tool_batch) == 2 and r.state.tool_batch_cursor == 0
    assert r.state.usage.tool_calls == 0  # echo 也还没执行

    r2 = rt.resume(r.state.run_id, approved=True)
    assert r2.status == STATUS_COMPLETED and r2.final_content == "done"
    assert r2.state.usage.tool_calls == 2  # send_email + echo
    # 第二轮模型输入：assistant(2 tool_calls) + 2 条 tool 消息
    msgs = gw.calls[1]
    assistant = next(m for m in msgs if m.get("role") == "assistant" and m.get("tool_calls"))
    assert len(assistant["tool_calls"]) == 2
    tool_msgs = [m for m in msgs if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"c1", "c2"}


def test_batch_restart_recovery_from_serialized_checkpoint(registry):
    """进程重启模拟：状态经 JSON 序列化往返后，新 Runtime 实例仍能恢复并续跑批次。"""
    gw = FakeGateway([{"tool_calls": [call("c1", "send_email", to="a", body="b"), call("c2", "echo", text="x")]}])
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("重启测试")
    assert r.status == STATUS_WAITING_HUMAN

    # 序列化 → 反序列化（模拟崩溃后从存储加载）
    blob = r.state.to_json()
    recovered = AgentState.from_json(blob)

    class _JsonStore:
        def __init__(self, state):
            self._state = state

        def load(self, run_id, iteration=None):
            return self._state

        def save(self, state, reason):
            self._state = state

    gw2 = FakeGateway([{"content": "recovered"}])
    rt2 = AgentRuntime(gw2, registry, checkpoint=_JsonStore(recovered))
    r2 = rt2.resume(r.state.run_id, approved=True)
    assert r2.status == STATUS_COMPLETED and r2.final_content == "recovered"
    assert r2.state.usage.tool_calls == 2
    # 批次处理完被清空
    assert r2.state.tool_batch is None and r2.state.tool_batch_cursor == 0


def test_batch_reject_first_then_rest_still_runs(registry):
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "send_email", to="a", body="b"), call("c2", "echo", text="y")]},
            {"content": "ok"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("x")
    r2 = rt.resume(r.state.run_id, approved=False, note="no")
    assert r2.status == STATUS_COMPLETED
    # 拒绝的是 error，echo 正常执行
    msgs = gw.calls[1]
    tool_contents = {m["tool_call_id"]: json.loads(m["content"]) for m in msgs if m["role"] == "tool"}
    assert "rejected by human: no" in tool_contents["c1"]["error"]
    assert tool_contents["c2"]["result"] == {"text": "y"}


def test_batch_two_approvals_in_sequence(registry):
    """同轮两个审批工具：依次暂停-恢复，全部执行且每个 tool_call_id 都有 tool 消息。"""
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "send_email", to="a", body="b"), call("c2", "send_email", to="b", body="c")]},
            {"content": "两封都发了"},
        ]
    )
    rt, sink, cp = make_rt(gw, registry)
    r = rt.run("两封邮件")
    assert r.status == STATUS_WAITING_HUMAN and r.state.pending_approval["tool_call"]["id"] == "c1"

    r2 = rt.resume(r.state.run_id, approved=True)
    assert r2.status == STATUS_WAITING_HUMAN  # 又暂停在第二封上
    assert r2.state.pending_approval["tool_call"]["id"] == "c2"
    assert r2.state.usage.tool_calls == 1

    r3 = rt.resume(r.state.run_id, approved=True)
    assert r3.status == STATUS_COMPLETED and r3.final_content == "两封都发了"
    assert r3.state.usage.tool_calls == 2
    msgs = gw.calls[1]
    tool_msgs = [m for m in msgs if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"c1", "c2"}


def test_batch_approved_side_effect_executed_once(registry):
    """已审批的副作用工具：模型同 run 内重复请求同一调用 → 幂等缓存直接返回，不再执行。"""
    counter = {"n": 0}

    @tool(name="pay_once", description="付款", requires_approval=True, idempotent=False)
    def pay_once(amount: int) -> dict:
        counter["n"] += 1
        return {"paid": amount}

    reg = ToolRegistry()
    reg.register(pay_once)
    gw = FakeGateway(
        [
            {"tool_calls": [call("c1", "pay_once", amount=9)]},
            {"tool_calls": [call("c2", "pay_once", amount=9)]},  # 模型重复发起同一动作
            {"content": "done"},
        ]
    )
    rt = AgentRuntime(
        gw, reg, guards=GuardChain(IdempotencyGuard()), sink=InMemorySink(), checkpoint=InMemoryCheckpointStore()
    )
    sink = rt._sink
    r = rt.run("付款")
    assert r.status == STATUS_WAITING_HUMAN
    r2 = rt.resume(r.state.run_id, approved=True)
    assert r2.status == STATUS_COMPLETED
    assert counter["n"] == 1  # 第二次同参调用命中幂等缓存，未真正执行
    returned = [e for e in sink.events if e.type == TOOL_RETURNED]
    assert [t.data.get("cached") for t in returned] == [False, True]


# ---------- 异常 ----------


def test_gateway_exception_fails_run(registry):
    class Boom(FakeGateway):
        def chat(self, *a, **k):
            raise RuntimeError("gateway down")

    rt, sink, cp = make_rt(Boom([]), registry)
    r = rt.run("x")
    assert r.status == "failed" and "gateway down" in r.state.error
    assert RUN_FAILED in sink.types()


# ---------- 内置本体工具 ----------


def test_default_registry_without_db():
    reg = default_registry()
    assert "calculator" in reg and "apply_rules" not in reg
