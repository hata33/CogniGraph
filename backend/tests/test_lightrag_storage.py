"""LightRAG 存储后端选择：本地文件（默认） vs PostgreSQL（多实例部署）。

诚实边界：本测试只验证构造参数的选择逻辑，不连真实 PG——连接行为由
vendor 源码自身保证。CI 环境无 PG 服务，跑真实 PG 需 deploy/compose.lightrag.yaml。
"""

import pytest

from app.rag import lightrag_bridge as bridge


@pytest.fixture(autouse=True)
def _clean_cache():
    bridge.drop_all_instances()
    yield
    bridge.drop_all_instances()


def test_default_storage_is_local_files(monkeypatch):
    """不配 CG_LIGHTRAG_STORAGE → 默认本地文件存储（零依赖模式不变）。"""
    monkeypatch.delenv("CG_LIGHTRAG_STORAGE", raising=False)
    rag = bridge.get_lightrag("storage-default-test")
    assert rag.kv_storage == "JsonKVStorage"
    assert rag.vector_storage == "NanoVectorDBStorage"
    assert rag.graph_storage == "NetworkXStorage"
    assert rag.doc_status_storage == "JsonDocStatusStorage"


@pytest.fixture
def _pg_env(monkeypatch):
    """PG 存储类构造时校验 POSTGRES_*；给假值只验证选择逻辑（不真连）。"""
    for k, v in {
        "POSTGRES_HOST": "localhost", "POSTGRES_PORT": "5433",
        "POSTGRES_USER": "t", "POSTGRES_PASSWORD": "t", "POSTGRES_DATABASE": "t",
    }.items():
        monkeypatch.setenv(k, v)


def test_postgres_storage_selected_by_env(monkeypatch, _pg_env):
    """CG_LIGHTRAG_STORAGE=postgres → 四种存储切 PG 实现。"""
    monkeypatch.setenv("CG_LIGHTRAG_STORAGE", "postgres")
    rag = bridge.get_lightrag("storage-pg-test")
    assert rag.kv_storage == "PGKVStorage"
    assert rag.vector_storage == "PGVectorStorage"
    assert rag.graph_storage == "PGGraphStorage"
    assert rag.doc_status_storage == "PGDocStatusStorage"


def test_unknown_backend_rejected(monkeypatch):
    """未知后端名 → 明确报错，不静默回退本地。"""
    monkeypatch.setenv("CG_LIGHTRAG_STORAGE", "redis-without-config")
    with pytest.raises(ValueError, match="unknown.*storage.*backend"):
        bridge.get_lightrag("storage-bad-test")


def test_pg_workspace_isolated_per_index(monkeypatch, _pg_env):
    """PG 模式下 workspace 随索引名隔离（同一库多索引互不串数据）。"""
    monkeypatch.setenv("CG_LIGHTRAG_STORAGE", "postgres")
    rag = bridge.get_lightrag("ws-index-a")
    assert rag.workspace == "ws-index-a"
