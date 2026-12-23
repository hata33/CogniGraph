from pathlib import Path

import pytest

from app.llm.registry import RegistryError, load_registry
from app.llm.router import plan

FIXTURE = Path(__file__).parent / "fixtures" / "models.yaml"


def test_unknown_model_raises(registry):
    with pytest.raises(RegistryError):
        registry.get("nope")


def test_no_keys_means_no_candidates(registry):
    assert plan(registry, "chat") == []


def test_task_routes_to_models_with_matching_tag_first(registry, monkeypatch):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")
    monkeypatch.setenv("TEST_REASON_KEY", "k")
    assert [m.name for m in plan(registry, "reasoning")] == ["m-reason", "m-chat"]


def test_unavailable_model_is_skipped(registry, monkeypatch):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")  # 只配置一个密钥
    assert [m.name for m in plan(registry, "chat")] == ["m-chat"]


def test_unknown_task_falls_back_to_chat_tag(registry, monkeypatch):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")
    monkeypatch.setenv("TEST_REASON_KEY", "k")
    assert [m.name for m in plan(registry, "whatever")] == ["m-chat", "m-reason"]


def test_requested_model_goes_first_then_others(registry, monkeypatch):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")
    monkeypatch.setenv("TEST_REASON_KEY", "k")
    assert [m.name for m in plan(registry, "chat", requested="m-reason")] == ["m-reason", "m-chat"]


def test_requested_but_unconfigured_model_falls_back(registry, monkeypatch):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")
    assert [m.name for m in plan(registry, "chat", requested="m-reason")] == ["m-chat"]


def test_default_registry_loads(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    reg = load_registry()
    assert {"deepseek-chat", "qwen-plus", "qwen-turbo", "deepseek-reasoner"} <= set(reg.models)
    assert [m.name for m in plan(reg, "planning")] == []
