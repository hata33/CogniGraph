"""Agent API：run → waiting_human → resume → events / checkpoints，走真实 DB。"""

import pytest

from app.api.routes import agent as agent_route
from tests.test_agent_runtime import FakeGateway, call


@pytest.fixture
def fake_gateway(monkeypatch, db):
    """替换 get_gateway：返回脚本化的 FakeGateway。"""

    def install(script):
        gw = FakeGateway(script)
        monkeypatch.setattr(agent_route, "get_gateway", lambda: gw)
        return gw

    return install


def test_full_lifecycle_with_db(client, db, fake_gateway):
    # 需要一个 published 本体让本体工具能 resolve version；这里只用 calculator + send_email
    from app.agent.builtin_tools import calculator
    from app.agent.tools import ToolRegistry, tool

    reg = ToolRegistry()
    reg.register(calculator)

    @tool(name="send_email", description="发邮件", requires_approval=True, idempotent=False)
    def send_email(to: str) -> dict:
        return {"sent": to}

    reg.register(send_email)
    import app.api.routes.agent as ar

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(ar, "default_registry", lambda db_, version_id=None: reg)
    try:
        fake_gateway(
            [
                {"tool_calls": [call("c1", "calculator", expression="7*6")]},
                {"tool_calls": [call("c2", "send_email", to="a@b.c")]},
                {"content": "完成"},
            ]
        )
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
    finally:
        monkeypatch.undo()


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
    monkeypatch.setattr(agent_route, "default_registry", lambda db_, version_id=None: reg)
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
    import app.api.routes.agent as ar

    monkeypatch.setattr(ar, "default_registry", lambda db_, version_id=None: reg)
    monkeypatch.setattr(
        ar,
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
