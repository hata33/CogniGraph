"""Agent API：run → waiting_human → resume → events / checkpoints，走真实 DB。"""

import pytest

import app.agent.factory as agent_factory
import app.api.routes.llm as llm_route
from tests.test_agent_runtime import FakeGateway, call


@pytest.fixture
def fake_gateway(monkeypatch, db):
    """替换 get_gateway：返回脚本化的 FakeGateway。
    factory.build_runtime 在调用时从 app.api.routes.llm 取 gateway，patch 该模块即可全局生效。"""

    def install(script):
        gw = FakeGateway(script)
        monkeypatch.setattr(llm_route, "get_gateway", lambda: gw)
        return gw

    return install


def use_registry(monkeypatch, reg):
    """替换 factory 的 registry 构建（同时决定 /run、/stream、resume 的工具集）。"""
    monkeypatch.setattr(agent_factory, "default_registry", lambda db_, version_id=None: reg)


def test_full_lifecycle_with_db(client, db, fake_gateway, monkeypatch):
    # 需要一个 published 本体让本体工具能 resolve version；这里只用 calculator + send_email
    from app.agent.builtin_tools import calculator
    from app.agent.tools import ToolRegistry, tool

    reg = ToolRegistry()
    reg.register(calculator)

    @tool(name="send_email", description="发邮件", requires_approval=True, idempotent=False)
    def send_email(to: str) -> dict:
        return {"sent": to}

    reg.register(send_email)
    fake_gateway(
        [
            {"tool_calls": [call("c1", "calculator", expression="7*6")]},
            {"tool_calls": [call("c2", "send_email", to="a@b.c")]},
            {"content": "完成"},
        ]
    )
    use_registry(monkeypatch, reg)
    r = client.post("/api/agent/run", json={"task": "算完发邮件"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "waiting_human", body
    run_id = body["run_id"]
    assert body["pending_approval"]["tool_call"]["name"] == "send_email"
    assert body["usage"]["tool_calls"] == 1

    # 事件已落库
    ev = client.get(f"/api/agent/runs/{run_id}/events").json()["events"]
    types = [e["type"] for e in ev]
    assert types[:1] == ["run_started"] and "approval_requested" in types and types[-1] == "checkpoint_saved"
    seqs = [e["seq"] for e in ev]
    assert seqs == sorted(seqs)

    # checkpoint 已落库，回放第 2 轮
    cps = client.get(f"/api/agent/runs/{run_id}/checkpoints").json()["checkpoints"]
    assert [c["iteration"] for c in cps] == [1, 2]
    cp2 = client.get(f"/api/agent/runs/{run_id}/checkpoints/2").json()
    assert cp2["status"] == "waiting_human" and cp2["state"]["pending_approval"]["tool_call"]["id"] == "c2"
    # 完整配置已持久化（M1.1）：resume 能还原全部语义
    run_row = client.get(f"/api/agent/runs/{run_id}").json()
    assert run_row["config"]["max_iterations"] == 10
    assert run_row["config"]["task"] == "agent"

    # runs 列表
    runs = client.get("/api/agent/runs?status=waiting_human").json()["runs"]
    assert [x["run_id"] for x in runs] == [run_id]

    # 恢复
    r2 = client.post(f"/api/agent/runs/{run_id}/resume", json={"approved": True, "by": "boss"})
    assert r2.status_code == 200, r2.text
    assert r2.json()["status"] == "completed" and r2.json()["final_content"] == "完成"
    assert r2.json()["usage"]["tool_calls"] == 2

    # 事件 seq 续接（resume 从 last_seq 继续）
    ev2 = client.get(f"/api/agent/runs/{run_id}/events").json()["events"]
    assert len(ev2) > len(ev) and ev2[-1]["type"] == "checkpoint_saved"
    assert "run_completed" in [e["type"] for e in ev2]

    # 不能重复 resume
    r3 = client.post(f"/api/agent/runs/{run_id}/resume", json={"approved": True})
    assert r3.status_code == 409


def test_resume_not_found(client):
    assert client.post("/api/agent/runs/r_nope/resume", json={"approved": True}).status_code == 404
    assert client.get("/api/agent/runs/r_nope").status_code == 404
    assert client.get("/api/agent/runs/r_nope/events").status_code == 404
    assert client.get("/api/agent/runs/r_nope/checkpoints/1").status_code == 404


def test_list_tools(client, db):
    # 没有 published 本体时 default_registry 仍能构造，只有 calculator
    tools = client.get("/api/agent/tools").json()["tools"]
    assert "calculator" in [t["name"] for t in tools]


def test_run_without_model_returns_503(client):
    r = client.post("/api/agent/run", json={"task": "hi"})
    assert r.status_code == 503


def test_context_inspector_endpoint(client, db, fake_gateway, monkeypatch):
    """第 N 轮模型看到的上下文可从 checkpoint 回放。"""
    from app.agent.builtin_tools import calculator
    from app.agent.tools import ToolRegistry

    reg = ToolRegistry()
    reg.register(calculator)
    use_registry(monkeypatch, reg)
    fake_gateway([{"tool_calls": [call("c1", "calculator", expression="1+1")]}, {"content": "2"}])

    r = client.post("/api/agent/run", json={"task": "算", "tool_tags": ["math"]})
    assert r.status_code == 200 and r.json()["status"] == "completed"
    run_id = r.json()["run_id"]

    c1 = client.get(f"/api/agent/runs/{run_id}/context/1").json()
    assert c1["context"]["tool_names"] == ["calculator"]
    assert c1["context"]["message_count"] == 2  # system + user
    c2 = client.get(f"/api/agent/runs/{run_id}/context/2").json()
    assert c2["context"]["message_count"] == 4  # + assistant(tool_calls) + tool
    assert client.get(f"/api/agent/runs/{run_id}/context/99").status_code == 404
    assert client.get("/api/agent/runs/r_nope/context/1").status_code == 404


def test_stream_sse(client, db, monkeypatch):
    """SSE 实时执行：事件逐条流出，最后 run_final。"""
    import json as json_mod

    from app.agent.tools import ToolRegistry
    from app.agent.tools import tool as tool_dec

    reg = ToolRegistry()
    reg.register(tool_dec(lambda expression: {"value": 4}, name="calculator", description="计算"))
    use_registry(monkeypatch, reg)
    monkeypatch.setattr(
        llm_route,
        "get_gateway",
        lambda: FakeGateway(
            [
                {"tool_calls": [call("c1", "calculator", expression="2+2")]},
                {"content": "等于 4"},
            ]
        ),
    )

    r = client.post("/api/agent/stream", json={"task": "算 2+2"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    events = {}
    final = None
    for block in r.text.split("\n\n"):
        if not block.strip():
            continue
        lines = block.split("\n")
        etype = next((ln[7:] for ln in lines if ln.startswith("event: ")), None)
        data = next((ln[6:] for ln in lines if ln.startswith("data: ")), None)
        if etype:
            events[etype] = events.get(etype, 0) + 1
            if etype == "run_final":
                final = json_mod.loads(data)
    assert events.get("run_started") == 1
    assert events.get("tool_returned") == 1
    assert events.get("run_completed") == 1
    assert final and final["status"] == "completed" and final["final_content"] == "等于 4"


# ---------- V0.8 M1.1：/run 与 /stream 契约一致性 ----------


def _parse_sse(text: str):
    events = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        lines = block.split("\n")
        etype = next((ln[7:] for ln in lines if ln.startswith("event: ")), None)
        data = next((ln[6:] for ln in lines if ln.startswith("data: ")), None)
        if etype:
            import json as json_mod

            events.append((etype, json_mod.loads(data) if data else {}))
    return events


def test_run_and_stream_contract_budget_exceeded(client, db, fake_gateway, monkeypatch):
    """token_budget=1000、首轮即超限且带 tool_calls：/run 与 /stream 都必须 budget_exceeded。

    这是 M1.1 的核心回归：此前 /stream 的 Guard 用默认 50k，SSE 会错误地跑完并返回 completed。
    """
    from app.agent.tools import ToolRegistry
    from app.agent.tools import tool as tool_dec

    reg = ToolRegistry()
    reg.register(tool_dec(lambda expression: {"value": 1}, name="calculator", description="计算"))
    use_registry(monkeypatch, reg)

    script = [
        {"tool_calls": [call("c1", "calculator", expression="1+1")], "prompt_tokens": 900, "completion_tokens": 200}
    ]
    # /run
    fake_gateway(list(script))
    r_run = client.post("/api/agent/run", json={"task": "算", "token_budget": 1000})
    assert r_run.status_code == 200 and r_run.json()["status"] == "budget_exceeded", r_run.text

    # /stream：同一请求参数，同一结果
    fake_gateway(list(script))
    r_stream = client.post("/api/agent/stream", json={"task": "算", "token_budget": 1000})
    assert r_stream.status_code == 200
    events = _parse_sse(r_stream.text)
    final = dict(events).get("run_final", {})
    assert final.get("status") == "budget_exceeded", events


def test_run_and_stream_contract_allowlist(client, db, fake_gateway, monkeypatch):
    """allowlist 外的工具在两个接口中都必须被软拦截，不实际执行。"""
    from app.agent.tools import ToolRegistry
    from app.agent.tools import tool as tool_dec

    executed = {"n": 0}

    @tool_dec(name="danger", description="危险操作")
    def danger(x: int) -> dict:
        executed["n"] += 1
        return {"x": x}

    reg = ToolRegistry()
    reg.register(danger)
    use_registry(monkeypatch, reg)

    script = [{"tool_calls": [call("c1", "danger", x=1)]}, {"content": "ok"}]
    fake_gateway(list(script))
    r_run = client.post("/api/agent/run", json={"task": "试试", "tool_allowlist": []})  # 空集 = 全禁
    assert r_run.status_code == 200
    assert r_run.json()["status"] == "completed"  # 软拦截不终止
    assert executed["n"] == 0  # 但工具从未执行
    # 持久化配置里 allowlist 是空列表（区别于 None=全部）
    run_row = client.get(f"/api/agent/runs/{r_run.json()['run_id']}").json()
    assert run_row["config"]["tool_allowlist"] == []

    fake_gateway(list(script))
    r_stream = client.post("/api/agent/stream", json={"task": "试试", "tool_allowlist": []})
    final = dict(_parse_sse(r_stream.text)).get("run_final", {})
    assert final.get("status") == "completed" and executed["n"] == 0


def test_run_and_stream_contract_max_iterations(client, db, fake_gateway, monkeypatch):
    """max_iterations=1：首轮带 tool_calls 后两接口都必须以 max_iterations 终止。"""
    from app.agent.tools import ToolRegistry
    from app.agent.tools import tool as tool_dec

    reg = ToolRegistry()
    reg.register(tool_dec(lambda x: {"value": x}, name="echo", description="回显"))
    use_registry(monkeypatch, reg)

    script = [{"tool_calls": [call("c1", "echo", x=1)]}, {"tool_calls": [call("c2", "echo", x=2)]}, {"content": "done"}]
    fake_gateway(list(script))
    r_run = client.post("/api/agent/run", json={"task": "x", "max_iterations": 1, "idempotency": False})
    assert r_run.json()["status"] == "max_iterations"

    fake_gateway(list(script))
    r_stream = client.post("/api/agent/stream", json={"task": "x", "max_iterations": 1, "idempotency": False})
    final = dict(_parse_sse(r_stream.text)).get("run_final", {})
    assert final.get("status") == "max_iterations"


def test_empty_allowlist_blocks_execution_not_just_display(client, db, fake_gateway, monkeypatch):
    """空 allowlist：展示侧不提供工具 schema，执行侧 Guard 全拦（M1.1 展示/执行分离验证）。"""
    from app.agent.tools import ToolRegistry
    from app.agent.tools import tool as tool_dec

    reg = ToolRegistry()
    reg.register(tool_dec(lambda x: {"value": x}, name="t1", description="t1"))
    use_registry(monkeypatch, reg)
    fake_gateway([{"content": "ok"}])
    r = client.post("/api/agent/run", json={"task": "x", "tool_allowlist": []})
    assert r.status_code == 200
    # context_assembled 事件里 tool_names 应为空
    run_id = r.json()["run_id"]
    ev = client.get(f"/api/agent/runs/{run_id}/events").json()["events"]
    ctx = next(e for e in ev if e["type"] == "context_assembled")
    assert ctx["data"]["tool_names"] == []


# ---------- V0.8 M1.2：多工具审批批次 ----------


def test_multi_tool_batch_first_needs_approval(client, db, fake_gateway, monkeypatch):
    """同轮 [需审批, 普通工具]：暂停时批次与游标已持久化；恢复后剩余工具继续执行。"""
    from app.agent.builtin_tools import calculator
    from app.agent.tools import ToolRegistry, tool

    reg = ToolRegistry()
    reg.register(calculator)

    @tool(name="send_email", description="发邮件", requires_approval=True, idempotent=False)
    def send_email(to: str) -> dict:
        return {"sent": to}

    reg.register(send_email)
    use_registry(monkeypatch, reg)
    fake_gateway(
        [
            {"tool_calls": [call("c1", "send_email", to="a@b.c"), call("c2", "calculator", expression="1+1")]},
            {"content": "完成"},
        ]
    )
    r = client.post("/api/agent/run", json={"task": "发邮件并计算"})
    body = r.json()
    assert body["status"] == "waiting_human"
    run_id = body["run_id"]
    assert body["usage"]["tool_calls"] == 0  # 暂停时 calculator 也还没执行
    # 审批事件带批次信息
    ev = client.get(f"/api/agent/runs/{run_id}/events").json()["events"]
    appr = next(e for e in ev if e["type"] == "approval_requested")
    assert appr["data"]["batch_size"] == 2 and appr["data"]["batch_index"] == 0

    # 恢复（批准）：send_email 执行 + calculator 补跑，全部 tool_call 都有 tool 消息
    r2 = client.post(f"/api/agent/runs/{run_id}/resume", json={"approved": True})
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert b2["status"] == "completed" and b2["final_content"] == "完成"
    assert b2["usage"]["tool_calls"] == 2  # send_email + calculator 都执行了
    # 第二轮模型输入必须包含两条 tool 结果（消息配对完整）
    ev2 = client.get(f"/api/agent/runs/{run_id}/events").json()["events"]
    tools_returned = [e for e in ev2 if e["type"] == "tool_returned"]
    assert {t["data"]["tool_call_id"] for t in tools_returned} == {"c1", "c2"}
    # checkpoint 回放：assistant 带 2 个 tool_calls，后面紧跟 2 条 tool 消息
    cp = client.get(f"/api/agent/runs/{run_id}/checkpoints/2").json()
    msgs = cp["state"]["messages"]
    assistant = next(m for m in msgs if m.get("tool_calls"))
    assert len(assistant["tool_calls"]) == 2
    tool_msgs = [m for m in msgs if m["role"] == "tool"]
    assert {m["tool_call_id"] for m in tool_msgs} == {"c1", "c2"}


def test_multi_tool_batch_two_approvals_in_sequence(client, db, fake_gateway, monkeypatch):
    """同轮两个工具都需要审批：依次暂停-恢复，全部执行且各只执行一次。"""
    from app.agent.tools import ToolRegistry, tool

    sends = []

    @tool(name="pay_a", description="付款A", requires_approval=True, idempotent=False)
    def pay_a(amount: int) -> dict:
        sends.append(("a", amount))
        return {"paid": "a"}

    @tool(name="pay_b", description="付款B", requires_approval=True, idempotent=False)
    def pay_b(amount: int) -> dict:
        sends.append(("b", amount))
        return {"paid": "b"}

    reg = ToolRegistry()
    reg.register(pay_a)
    reg.register(pay_b)
    use_registry(monkeypatch, reg)
    fake_gateway(
        [
            {"tool_calls": [call("c1", "pay_a", amount=1), call("c2", "pay_b", amount=2)]},
            {"content": "都付了"},
        ]
    )
    r = client.post("/api/agent/run", json={"task": "付两笔"})
    assert r.json()["status"] == "waiting_human"
    run_id = r.json()["run_id"]

    # 批准第一个 → 暂停等第二个（同批游标推进）
    r2 = client.post(f"/api/agent/runs/{run_id}/resume", json={"approved": True})
    assert r2.status_code == 200 and r2.json()["status"] == "waiting_human"
    assert sends == [("a", 1)]
    # 第二个审批的 tool_call 是 pay_b
    assert r2.json()["pending_approval"]["tool_call"]["name"] == "pay_b"

    # 拒绝第二个 → error 作为 tool 消息，run 继续
    r3 = client.post(f"/api/agent/runs/{run_id}/resume", json={"approved": False})
    assert r3.status_code == 200 and r3.json()["status"] == "completed"
    assert sends == [("a", 1)]  # pay_b 被拒，从未执行
    # 每个 tool_call_id 都有 tool 消息
    ev = client.get(f"/api/agent/runs/{run_id}/events").json()["events"]
    returned = {e["data"]["tool_call_id"]: e["data"] for e in ev if e["type"] == "tool_returned"}
    assert set(returned) == {"c1", "c2"}
    assert returned["c2"]["rejected"] is True


def test_approval_reject_first_then_rest_still_run(client, db, fake_gateway, monkeypatch):
    """拒绝第一个审批工具：同批剩余普通工具照常执行，消息配对完整。"""
    from app.agent.tools import ToolRegistry, tool

    calls_made = []

    @tool(name="needs_ok", description="需审批", requires_approval=True, idempotent=False)
    def needs_ok(x: int) -> dict:
        calls_made.append("needs_ok")
        return {"ok": x}

    @tool(name="plain", description="普通工具")
    def plain(x: int) -> dict:
        calls_made.append("plain")
        return {"value": x}

    reg = ToolRegistry()
    reg.register(needs_ok)
    reg.register(plain)
    use_registry(monkeypatch, reg)
    fake_gateway(
        [
            {"tool_calls": [call("c1", "needs_ok", x=1), call("c2", "plain", x=2)]},
            {"content": "done"},
        ]
    )
    r = client.post("/api/agent/run", json={"task": "x"})
    assert r.json()["status"] == "waiting_human"
    run_id = r.json()["run_id"]
    r2 = client.post(f"/api/agent/runs/{run_id}/resume", json={"approved": False})
    assert r2.status_code == 200 and r2.json()["status"] == "completed"
    assert calls_made == ["plain"]  # 被拒的不执行，普通工具执行
    assert r2.json()["usage"]["tool_calls"] == 1
