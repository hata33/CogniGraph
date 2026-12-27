from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("seconds", [0.125, 0.25])
def test_qa_latency(monkeypatch, seconds):
    from app.api.routes import llm
    from app.evaluation import targets
    from app.rag import service as rag

    clock = iter([0, seconds, seconds + 0.5])
    monkeypatch.setattr(targets, "perf_counter", lambda: next(clock), raising=False)
    monkeypatch.setattr(rag, "search", lambda *_a, **_kw: {"hits": [{}], "trace": {"returned": 1}})
    monkeypatch.setattr(
        llm, "get_gateway", lambda: SimpleNamespace(chat=lambda *a, **kw: SimpleNamespace(content="ok"))
    )
    result = targets.RagQATarget(None).run("test")
    assert result.trace["retrieval_latency_ms"] == seconds * 1000
    assert result.trace["generation_latency_ms"] == 500
    assert result.trace["returned"] == 1
    assert result.latency_ms == seconds * 1000 + 500
