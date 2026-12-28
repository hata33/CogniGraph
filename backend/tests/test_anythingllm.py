"""AnythingLLM 集成层：workspace 管理与 RAG 问答走其开发者 API。

集成模式与 LightRAG 一致（Adapter/Provider，不侵入核心检索算法）：
- workspace ≈ 知识库维度；文档上传→embed 进 workspace；chat 带 RAG 引用
- 无实例/无密钥时诚实报 unavailable（不伪造命中）
- Agent 工具 search_kb 可选接入（白名单控制）
"""

from unittest.mock import MagicMock

import pytest

from app.rag.anythingllm import AnythingLLMClient, AnythingLLMRetriever, AnythingLLMUnavailable


class _FakeResponse:
    def __init__(self, status_code, json_data):
        self.status_code = status_code
        self._json = json_data

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_client_requires_base_url_and_key():
    """诚实失败：未配置实例地址或密钥 → 构造时明确报错，不静默返回空。"""
    with pytest.raises(AnythingLLMUnavailable, match="base_url"):
        AnythingLLMClient(base_url="", api_key="k")
    with pytest.raises(AnythingLLMUnavailable, match="api_key"):
        AnythingLLMClient(base_url="http://localhost:3001", api_key="")


def test_client_from_env(monkeypatch):
    monkeypatch.setenv("CG_ANYTHINGLLM_BASE_URL", "http://localhost:3001")
    monkeypatch.setenv("CG_ANYTHINGLLM_API_KEY", "test-key")
    c = AnythingLLMClient.from_env()
    assert c.base_url == "http://localhost:3001"
    assert c.api_key == "test-key"


def test_unreachable_instance_is_honest_not_fake(monkeypatch):
    """实例不可达 → 检索结果 warnings 记录原因，hits 为空，不伪造内容。"""
    monkeypatch.setenv("CG_ANYTHINGLLM_BASE_URL", "http://localhost:59999")
    monkeypatch.setenv("CG_ANYTHINGLLM_API_KEY", "k")
    r = AnythingLLMRetriever().retrieve(
        __import__("app.rag.unified", fromlist=["RetrievalRequest"]).RetrievalRequest(query="测试")
    )
    assert r.hits == []
    assert r.warnings and "unavailable" in r.warnings[0].lower() or any("连接" in w for w in r.warnings)


def test_retriever_returns_workspace_hits(monkeypatch):
    """正常路径：chat 返回带引用的 RAG 回答 → 协议结构完整（answer + sources + hits）。"""
    from app.rag.unified import RetrievalRequest

    client = MagicMock(spec=AnythingLLMClient)
    client.workspace_chat.return_value = {
        "textResponse": "资产负债率超过 75% 应列为高风险企业。",
        "sources": [{"title": "04-policy.md", "chunk": "第五条…资产负债率超过 75%"}],
    }
    r = AnythingLLMRetriever(client=client).retrieve(
        RetrievalRequest(query="高风险判定标准", index_name="risk-wiki")
    )
    assert "75%" in r.answer
    assert r.hits and r.hits[0].source == "04-policy.md"
    assert r.trace["workspace"] == "risk-wiki"
    client.workspace_chat.assert_called_once()


def test_retriever_registered_in_unified_registry(monkeypatch):
    """Provider 注册表包含 anythingllm——统一检索协议的第三引擎。"""
    from app.rag.unified import get_registry

    monkeypatch.setenv("CG_ANYTHINGLLM_BASE_URL", "http://localhost:3001")
    monkeypatch.setenv("CG_ANYTHINGLLM_API_KEY", "k")
    reg = get_registry()
    assert "anythingllm" in reg.names()


def test_workspace_crud_passthrough(monkeypatch):
    """workspace 管理：创建/列表/删除 走 client 透传，参数形状正确。"""
    monkeypatch.setenv("CG_ANYTHINGLLM_BASE_URL", "http://localhost:3001")
    monkeypatch.setenv("CG_ANYTHINGLLM_API_KEY", "k")
    c = AnythingLLMClient.from_env()
    c._session = MagicMock()
    c._session.request.return_value = _FakeResponse(200, {"workspaces": [{"slug": "kb1", "name": "KB1"}]})
    assert c.list_workspaces() == [{"slug": "kb1", "name": "KB1"}]
    c._session.request.assert_called_once()
    args, kwargs = c._session.request.call_args
    assert kwargs.get("headers", {}).get("Authorization") == "Bearer k"
