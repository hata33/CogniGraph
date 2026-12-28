import json
from threading import Barrier

import pytest
from pydantic import ValidationError

from app.agent.supervisor import Supervisor, SupervisorRequest
from app.api.routes import llm
from tests.test_agent_runtime import FakeGateway

URL = "/api/agent/supervisor"


def worker(key, *deps, tools=()):
    return dict(id=key, role="analyst", task=key, criteria="provide evidence", depends_on=deps, tools=list(tools))


def text(value):
    return {"content": value}


def test_auto_plan_and_review(client, monkeypatch):
    plan = {"workers": [worker("a"), worker("b", "a")]}
    passed = text('{"decision":"pass","issues":[]}')
    gw = FakeGateway(
        [
            text(json.dumps(plan)),
            text("draft"),
            text('{"decision":"revise","issues":["fix"]}'),
            text("accepted evidence"),
            passed,
            text("analysis"),
            passed,
            text("synthesis"),
        ]
    )
    monkeypatch.setattr(llm, "get_gateway", lambda: gw)
    response = client.post(URL, json={"task": "research"})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["status"] == "completed", report
    assert report["final_content"] == "synthesis"
    assert "accepted evidence" in str(gw.calls[5]) and "draft" not in str(gw.calls[5])
    assert len(report["workers"]["a"]["verification"]) == 2
    assert report["workers"]["a"]["run_id"] != report["workers"]["b"]["run_id"]


def test_parallel_and_join():
    barrier = Barrier(2, timeout=8)

    class ConcurrentGateway(FakeGateway):
        def chat(self, messages, **kwargs):
            prompt = messages[-1]["content"]
            if '"assignment": "c"' in prompt:
                assert "result-a" in prompt and "result-b" in prompt
            elif "assignment" in prompt:
                barrier.wait()
                assert kwargs["db"] is not None
                key = json.loads(prompt.split("\n")[0])["assignment"]
                return FakeGateway([text("result-" + key)]).chat(messages)
            return super().chat(messages, **kwargs)

    req = SupervisorRequest(
        task="parallel", verify=False, plan={"workers": [worker("c", "a", "b"), worker("a"), worker("b")]}
    )
    report = Supervisor(lambda: ConcurrentGateway([text("ok")])).run(req)
    assert report["final_content"] == "ok", report


def test_rejected_result_blocks_descendants():
    gw = FakeGateway([text("draft"), text('{"decision":"escalate","issues":["missing"]}')])
    req = SupervisorRequest(task="test", plan={"workers": [worker("a"), worker("b", "a"), worker("c", "b")]})
    report = Supervisor(lambda: gw).run(req)
    assert report["status"] == "incomplete" and report["final_content"] is None
    assert report["workers"]["a"]["status"] == "needs_review"
    assert report["workers"]["a"]["answer"] is None
    assert report["workers"]["c"]["status"] == "skipped"
    assert len(gw.calls) == 2


@pytest.mark.parametrize(
    "workers",
    [
        [worker("a", "b"), worker("b", "a")],
        [worker("a", "unknown")],
        [worker("a"), worker("a")],
        [worker("a", tools=["calculator"])],
    ],
)
def test_invalid_plan(workers):
    with pytest.raises(ValidationError):
        SupervisorRequest(task="test", plan={"workers": workers})


def test_planner_cannot_expand_permissions(client, monkeypatch):
    gw = FakeGateway([text(json.dumps({"workers": [worker("a", tools=["spawn_subtask"])]}))])
    monkeypatch.setattr(llm, "get_gateway", lambda: gw)
    assert client.post(URL, json={"task": "test"}).status_code == 502
    assert len(gw.calls) == 1


def test_summary_failure_keeps_results():
    gw = FakeGateway([text("good"), text("")])
    report = Supervisor(lambda: gw).run(SupervisorRequest(task="x", verify=False, plan={"workers": [worker("a")]}))
    assert report["status"] == "incomplete"
    assert report["workers"]["a"]["answer"] == "good"


def test_worker_tool_guard():
    from tests.test_agent_runtime import call

    gw = FakeGateway(
        [
            {"tool_calls": [call("1", "calculator", expression="7*8")]},
            {"tool_calls": [call("2", "spawn_subtask", task="nested")]},
            text("56"),
            text("56"),
        ]
    )
    req = SupervisorRequest(
        task="calculate",
        tool_allowlist={"calculator"},
        verify=False,
        plan={"workers": [worker("math", tools=["calculator"])]},
    )
    report = Supervisor(lambda: gw).run(req)
    assert report["status"] == "completed", report
    assert "56" in str(gw.calls[1][-1])
    assert "not available" in str(gw.calls[2][-1])
    assert len(gw.calls) == 4
