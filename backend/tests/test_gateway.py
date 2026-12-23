import json

import httpx
import pytest
from sqlalchemy import select

from app.llm.gateway import ChatResult, LLMError, LLMGateway
from app.llm.router import NoModelAvailable
from app.models import LLMRequestLog

MESSAGES = [{"role": "user", "content": "hi"}]


def _ok(model):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "usage": {"prompt_tokens": 5, "completion_tokens": 3},
        },
    )


def _transport(handler):
    return httpx.MockTransport(handler)


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")
    monkeypatch.setenv("TEST_REASON_KEY", "k")


def test_gateway_uses_first_candidate_and_logs(keys, db, registry):
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return _ok("m-chat")

    gw = LLMGateway(registry, client=httpx.Client(transport=_transport(handler)))
    r = gw.chat(MESSAGES, task="classification", json_mode=True, db=db)
    assert r.model == "m-chat" and r.json() == {"ok": True}
    assert calls == ["chat.test"]
    assert r.prompt_tokens == 5 and r.completion_tokens == 3

    log = db.scalars(select(LLMRequestLog)).one()
    assert log.status == "success" and log.served_model == "m-chat" and log.task == "classification"


def test_gateway_fails_over_to_next_model(keys, db, registry):
    hosts = []

    def handler(req):
        hosts.append(req.url.host)
        if req.url.host == "chat.test":
            return httpx.Response(500, text="boom")
        return _ok("m-reason")

    gw = LLMGateway(registry, client=httpx.Client(transport=_transport(handler)))
    r = gw.chat(MESSAGES, db=db)
    assert r.model == "m-reason"
    assert hosts == ["chat.test", "reason.test"]
    assert r.attempts[0]["ok"] is False and "HTTP 500" in r.attempts[0]["error"]

    log = db.scalars(select(LLMRequestLog)).one()
    assert log.attempt_trace and json.loads(log.attempt_trace)[0]["model"] == "m-chat"


def test_gateway_all_failed_logs_failure(keys, db, registry):
    gw = LLMGateway(registry, client=httpx.Client(transport=_transport(lambda r: httpx.Response(429, text="rate"))))
    with pytest.raises(LLMError, match="all models failed"):
        gw.chat(MESSAGES, db=db)
    log = db.scalars(select(LLMRequestLog)).one()
    assert log.status == "failed" and log.served_model is None and "HTTP 429" in log.error


def test_gateway_network_error_triggers_failover(keys, registry):
    def handler(req):
        if req.url.host == "chat.test":
            raise httpx.ConnectTimeout("t")
        return _ok("m-reason")

    gw = LLMGateway(registry, client=httpx.Client(transport=_transport(handler)))
    assert gw.chat(MESSAGES).model == "m-reason"


def test_gateway_no_keys_raises(monkeypatch, registry):
    monkeypatch.delenv("TEST_CHAT_KEY", raising=False)
    monkeypatch.delenv("TEST_REASON_KEY", raising=False)
    gw = LLMGateway(registry, client=httpx.Client(transport=_transport(lambda r: _ok("x"))))
    with pytest.raises(NoModelAvailable):
        gw.chat(MESSAGES)


def test_gateway_malformed_response_is_failover(keys, registry):
    def handler(req):
        if req.url.host == "chat.test":
            return httpx.Response(200, json={"foo": 1})
        return _ok("m-reason")

    gw = LLMGateway(registry, client=httpx.Client(transport=_transport(handler)))
    assert gw.chat(MESSAGES).model == "m-reason"


def test_json_helper_strips_code_fence():
    assert ChatResult('```json\n{"a": 1}\n```', "m", "p", 0, 0, 0).json() == {"a": 1}
