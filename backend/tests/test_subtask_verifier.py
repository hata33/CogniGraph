import json

import pytest

from tests.test_agent_runtime import FakeGateway, call
from tests.test_multi_agent import _registry_with_spawner


def verdict(decision, *issues):
    return {"content": json.dumps({"decision": decision, "issues": issues})}


def run(gateway, **kwargs):
    tool = _registry_with_spawner(gateway).get("spawn_subtask")
    return tool.invoke({"task": "1+1", "acceptance_criteria": "仅数字", **kwargs})


def test_revision_and_isolation():
    gw = FakeGateway(
        [
            {"content": "two"},
            verdict("revise", "use digits"),
            {"content": "2"},
            verdict("pass"),
        ]
    )
    out = run(gw, subtask_prompt="private role")
    assert out["answer"] == "2" and out["status"] == "completed"
    assert [v["decision"] for v in out["verification"]] == ["revise", "pass"]
    assert gw.tools_seen[1:] == [None, None, None]
    assert json.loads(gw.calls[-1][1]["content"]) == {
        "task": "1+1",
        "criteria": "仅数字",
        "answer": "2",
    }
    assert len(gw.calls[-1]) == 2 and "private role" not in str(gw.calls[-1])


@pytest.mark.parametrize(
    "response,status",
    [
        (verdict("pass"), "completed"),
        (verdict("escalate", "missing evidence"), "needs_review"),
        (verdict("pass", "incorrect"), "blocked"),
        (verdict("revise", " "), "blocked"),
        ({"content": "invalid"}, "blocked"),
        ({"tool_calls": [call("x", "echo", text="x")]}, "blocked"),
    ],
)
def test_verdict(response, status):
    out = run(FakeGateway([{"content": "2"}, response]))
    assert out["status"] == status
    assert out["answer"] == ("2" if status == "completed" else None)


def test_exhaustion():
    gw = FakeGateway([{"content": "bad"}, verdict("revise", "fix")] * 2)
    out = run(gw)
    assert out["status"] == "exhausted" and out["answer"] is None
    assert len(gw.calls) == 4


def test_failed_review():
    out = run(FakeGateway([{"content": "draft"}]))
    assert out["status"] == "blocked" and out["answer"] is None


def test_invalid_request():
    gw = FakeGateway([])
    assert run(gw, acceptance_criteria=" ")["status"] == "blocked"
    assert "unknown subtools" in run(gw, subtools=["missing"])["error"]
    assert not gw.calls
