"""LLM Query Rewrite 与 API Reranker 适配器。"""

import json

import pytest

from app.rag.retriever import RetrievalConfig
from app.rag.rewrite_rerank import APIReranker, auto_query_rewriter, make_query_rewriter
from tests.test_agent_runtime import FakeGateway

# ---------- Query Rewrite ----------


def test_make_query_rewriter_produces_variants():
    variants = ["负债率怎么算", "debt ratio 计算", "总负债除以总资产"]
    gw = FakeGateway([{"content": json.dumps({"queries": variants}, ensure_ascii=False)}])
    qs = make_query_rewriter(gw)("资产负债率")
    assert qs == ["资产负债率"] + variants


def test_rewriter_truncates_to_n():
    gw = FakeGateway([{"content": json.dumps({"queries": ["a", "b", "c", "d", "e"]})}])
    assert make_query_rewriter(gw, n=2)("原查询") == ["原查询", "a", "b"]


def test_rewriter_failure_falls_back_to_single():
    gw = FakeGateway([{"content": "不是 JSON"}])
    assert make_query_rewriter(gw)("查询") == ["查询"]


def test_auto_rewriter_none_without_model(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    assert auto_query_rewriter() is None


def test_auto_rewriter_with_model(monkeypatch):
    """有密钥时返回 rewriter 函数（不实际调用）。"""
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    rw = auto_query_rewriter()
    assert callable(rw)


# ---------- API Reranker ----------


class FakeResponse:
    status_code = 200

    def __init__(self, results):
        self._results = results

    def json(self):
        return {"results": self._results}


def test_api_reranker_orders_by_relevance(retriever, monkeypatch):
    hits = retriever.search("资产负债率", RetrievalConfig(top_k=4))
    assert len(hits) >= 2
    second = hits[1]

    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    fake = FakeResponse([{"index": 1, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.1}])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("httpx.post", lambda *a, **k: fake)
        reordered = APIReranker()("资产负债率", hits)
    assert reordered[0].chunk_id == second.chunk_id  # index=1 相关性最高 → 提到最前
    assert reordered[0].rank_scores.get("rerank") == 0.9
    assert len(reordered) == len(hits)
    assert {h.chunk_id for h in reordered} == {h.chunk_id for h in hits}


def test_api_reranker_without_key_falls_back(retriever, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    hits = retriever.search("营业收入", RetrievalConfig(top_k=3))
    out = APIReranker()("营业收入", hits)
    assert {h.chunk_id for h in out} == {h.chunk_id for h in hits}


def test_api_reranker_http_error_falls_back(retriever, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")

    class ErrResp:
        status_code = 500

        def json(self):
            return {}

    monkeypatch.setattr("httpx.post", lambda *a, **k: ErrResp())
    hits = retriever.search("营业收入", RetrievalConfig(top_k=3))
    out = APIReranker()("营业收入", hits)
    assert {h.chunk_id for h in out} == {h.chunk_id for h in hits}


def test_api_reranker_dedupes(retriever, monkeypatch):
    """接口返回重复 index 时去重，不重复计分。"""
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    hits = retriever.search("营业收入", RetrievalConfig(top_k=3))
    fake = FakeResponse([{"index": 0, "relevance_score": 0.9}, {"index": 0, "relevance_score": 0.8}])
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("httpx.post", lambda *a, **k: fake)
        out = APIReranker()("营业收入", hits)
    assert len(out) == len(hits)


# ---------- service 集成 ----------


def test_search_with_rewrite_and_api_rerank_params(db, gateway, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    from app.documents.service import ingest
    from app.rag import service as rag_svc
    from app.rag.indexer import Indexer
    from app.rag.vector import HashingEmbedder

    ingest(db, gateway, "投资企业资产负债率超过75%应预警。".encode(), "制度.md")
    Indexer(db, embedder=HashingEmbedder(dim=64), name="default").build()
    # rewrite=True 但无密钥 → auto None → 单查询，不报错
    r = rag_svc.search(db, "资产负债率", top_k=2, rewrite=True, rerank="api")
    assert r["hits"]
    assert r["trace"]["rewritten"] == ["资产负债率"]
