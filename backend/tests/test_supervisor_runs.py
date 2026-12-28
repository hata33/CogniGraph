import json

from app.api.routes import llm
from app.api.routes.supervisor_runs import ACTIVE, save
from tests.test_agent_runtime import FakeGateway
from tests.test_supervisor import text, worker

URL = "/api/agent/supervisor/runs"


def test_persist_resume(client, monkeypatch):
    gw = FakeGateway([text("first"), text(""), text("second"), text("final")])
    monkeypatch.setattr(llm, "get_gateway", lambda: gw)
    req = {"task": "task", "verify": False, "plan": {"workers": [worker("a"), worker("b", "a")]}}
    res = client.post(URL, json=req)
    assert res.status_code == 202
    key = res.json()["id"]
    path = URL + "/" + key
    prior = client.get(path).json()
    assert prior["status"] == "incomplete", prior
    assert client.post(path + "/resume").status_code == 202
    final = client.get(path).json()
    assert final["final_content"] == "final", final
    assert prior["workers"]["a"]["run_id"] == final["workers"]["a"]["run_id"]
    assert len(gw.calls) == 4
    assert client.get(URL).json()[0]["id"] == key
    assert client.post(path + "/resume").status_code == 409
    assert client.post(path + "/pause").status_code == 409
    assert json.loads(client.get(path + "/events").text[6:])["attempt"] == 2


def test_pause_fences_attempt(client, monkeypatch):
    import app.api.routes.supervisor_runs as api

    monkeypatch.setattr(api, "execute", lambda *args: None)
    key = client.post(URL, json={"task": "x"}).json()["id"]
    path = URL + "/" + key
    assert client.post(path + "/pause").json()["status"] == "paused"
    assert not save(key, 1, ACTIVE, status="completed")
    assert client.post(path + "/resume").json()["attempt"] == 2
    assert not save(key, 1, ACTIVE, status="failed")
    assert client.post(path + "/resume").status_code == 409
    assert client.get(URL + "/missing").status_code == 404


def test_replan(client, monkeypatch):
    gw = FakeGateway([text(""), text(json.dumps({"workers": [worker("new")]})), text("answer"), text("final")])
    monkeypatch.setattr(llm, "get_gateway", lambda: gw)
    key = client.post(URL, json={"task": "x", "verify": False, "plan": {"workers": [worker("old")]}}).json()["id"]
    path = URL + "/" + key
    assert client.post(path + "/resume?replan=true").status_code == 202
    assert "old" in str(gw.calls[1])
    assert client.get(path).json()["workers"]["new"]["answer"] == "answer"
