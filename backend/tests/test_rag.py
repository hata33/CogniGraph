"""RAG Engine：分词、BM25、向量、RRF、Retriever、Indexer 持久化、Agent 工具、API。"""

import json
import math

import pytest

from app.agent.builtin_tools import default_registry
from app.documents.service import ingest
from app.models import Document
from app.rag import service as rag_service
from app.rag.bm25 import BM25Index
from app.rag.fusion import Hit, build_context, rrf_fuse
from app.rag.indexer import Indexer, RagIndex
from app.rag.retriever import ChunkMeta, RetrievalConfig, Retriever, phrase_boost_reranker
from app.rag.tokenizer import term_freqs, tokenize
from app.rag.vector import HashingEmbedder, VectorIndex, cosine

# ---------- tokenizer ----------


def test_tokenize_cjk_bigram_and_latin():
    assert tokenize("资产负债率") == ["资产", "产负", "负债", "债率"]
    assert tokenize("AI Agent 平台") == ["ai", "agent", "平台"]
    assert tokenize("债") == ["债"]  # 单字
    assert tokenize("") == [] and tokenize("，。！") == []
    assert term_freqs("资产负债 资产")["资产"] == 2


# ---------- BM25 ----------


DOCS = {
    "d1": "投资企业资产负债率超过百分之七十五应发出预警",
    "d2": "企业营业收入同比下降超过百分之二十需要关注",
    "d3": "AI Agent 平台的上下文工程",
    "d4": "资产负债率 = 总负债 / 总资产",
}


def test_bm25_ranks_relevant_first():
    idx = BM25Index()
    for k, v in DOCS.items():
        idx.add(k, v)
    res = idx.search("资产负债率预警")
    ids = [k for k, _ in res]
    assert set(ids[:2]) == {"d1", "d4"}  # 两篇含"资产负债率"的在前；d4 短且词频高可能排第一
    assert "d3" not in ids and "d2" not in ids


def test_bm25_idf_rare_term_beats_common():
    idx = BM25Index()
    for k, v in DOCS.items():
        idx.add(k, v)
    # "预警" 只在 d1 出现，"企业" 在 d1 d2 都出现；含稀有词的应该分更高
    assert idx.score("预警", "d1") > idx.score("企业", "d1")


def test_bm25_formula_matches_okapi():
    idx = BM25Index(k1=1.5, b=0.75)
    for k, v in DOCS.items():
        idx.add(k, v)
    d = idx._docs["d1"]
    tf = d.tf.get("资产", 0)
    n = idx._df.get("资产", 0)
    N = 4
    idf = math.log(1 + (N - n + 0.5) / (n + 0.5))
    expected = idf * (tf * 2.5) / (tf + 1.5 * (1 - 0.75 + 0.75 * d.length / idx.avgdl))
    assert math.isclose(idx.score("资产", "d1"), expected, rel_tol=1e-9)


def test_bm25_remove_and_serialization_roundtrip():
    idx = BM25Index()
    for k, v in DOCS.items():
        idx.add(k, v)
    idx.remove("d3")
    assert len(idx) == 3 and "d3" not in dict(idx.search("Agent"))
    restored = BM25Index.from_dict(json.loads(json.dumps(idx.to_dict())))
    assert restored.search("资产负债率预警") == idx.search("资产负债率预警")
    assert restored.avgdl == idx.avgdl
    # 重复 add 覆盖而非累加
    idx.add("d1", "x")
    assert idx._df.get("资产") == 1  # 只剩 d4


def test_bm25_empty_index():
    idx = BM25Index()
    assert idx.search("anything") == [] and idx.avgdl == 0.0


# ---------- vector ----------


def test_hashing_embedder_deterministic_and_normalized():
    e = HashingEmbedder(dim=64)
    a, b = e.embed("资产负债率"), e.embed("资产负债率")
    assert a == b
    assert math.isclose(sum(x * x for x in a), 1.0, rel_tol=1e-6)
    assert len(a) == 64
    assert e.embed("") == [0.0] * 64


def test_cosine_and_vector_index():
    e = HashingEmbedder(dim=64)
    assert cosine([1, 0], [1, 0]) == 1.0 and cosine([1, 0], [0, 1]) == 0.0
    assert cosine([1, 0], [1, 0, 0]) == 0.0  # 维度不同
    vi = VectorIndex(embedder=e)
    for k, v in DOCS.items():
        vi.add(k, v)
    res = vi.search("资产负债率怎么算")
    assert res and res[0][0] in ("d1", "d4")  # 两个含"资产负债率"的之一
    with pytest.raises(ValueError):
        vi.add_precomputed("x", [0.1] * 10)


# ---------- RRF ----------


def test_rrf_fuse_prefers_docs_in_both_lists():
    a = [("x", 9.0), ("y", 5.0), ("z", 1.0)]
    b = [("y", 0.9), ("w", 0.8), ("x", 0.5)]
    fused = rrf_fuse([a, b], k=60, top_k=10)
    ids = [k for k, _ in fused]
    assert ids[0] == "y"  # a 第 2 + b 第 1
    assert "x" in ids[:3]
    # 分数只看排名，不看原始分
    assert math.isclose(fused[0][1], 1 / 62 + 1 / 61)


def test_rrf_fuse_weights_and_validation():
    a = [("x", 1.0)]
    b = [("y", 1.0)]
    fused = rrf_fuse([a, b], weights=[2.0, 1.0])
    assert fused[0][0] == "x"
    with pytest.raises(ValueError):
        rrf_fuse([a, b], weights=[1.0])
    assert rrf_fuse([], top_k=5) == []


def test_build_context_with_citations():
    hits = [
        Hit(chunk_id=1, document_id=10, filename="制度.pdf", content="第一条", score=0.5, page_start=3),
        Hit(chunk_id=2, document_id=11, filename="报告.md", content="摘要", score=0.3),
    ]
    ctx, cites = build_context(hits)
    assert ctx.startswith("[1] (制度.pdf p.3) 第一条")
    assert "[2] (报告.md) 摘要" in ctx
    assert cites[0] == {"chunk_id": 1, "document_id": 10, "filename": "制度.pdf", "page": [3, None], "ref": 1}
    # max_chars 截断：第二块放不下就不放
    ctx2, cites2 = build_context(hits, max_chars=30)
    assert len(cites2) == 1


# ---------- Retriever ----------


@pytest.fixture
def retriever():
    e = HashingEmbedder(dim=128)
    bm25, vec = BM25Index(), VectorIndex(embedder=e)
    meta = {}
    for k, v in DOCS.items():
        bm25.add(k, v)
        vec.add(k, v)
        meta[k] = ChunkMeta(
            id=int(k[1:]),
            document_id=1 if k != "d2" else 2,
            filename="a.pdf",
            content=v,
            category="fin" if k != "d3" else "tech",
        )
    return Retriever(bm25=bm25, vector=vec, meta=meta)


def test_retriever_modes(retriever):
    bm = retriever.search("资产负债率", RetrievalConfig(mode="bm25"))
    ve = retriever.search("资产负债率", RetrievalConfig(mode="vector"))
    hy = retriever.search("资产负债率", RetrievalConfig(mode="hybrid"))
    assert all(isinstance(h, Hit) for h in hy)
    assert bm and ve and hy
    assert {h.chunk_id for h in bm} >= {1, 4}
    assert hy[0].sources  # hybrid 至少一路
    assert "bm25" in hy[0].rank_scores or "vector" in hy[0].rank_scores


def test_retriever_metadata_filter(retriever):
    hits = retriever.search("企业", RetrievalConfig(category="fin"))
    assert hits and all(h.category == "fin" for h in hits)
    assert retriever.search("企业", RetrievalConfig(category="nope")) == []
    assert retriever.search("企业", RetrievalConfig(document_id=2)) and all(
        h.document_id == 2 for h in retriever.search("企业", RetrievalConfig(document_id=2))
    )


def test_retriever_trace_and_multiquery(retriever):
    hits, trace = retriever.search("资产负债率", RetrievalConfig(top_k=2), with_trace=True)
    assert trace.query == "资产负债率" and trace.returned == 2 and trace.fused >= 2
    cfg = RetrievalConfig(query_rewriter=lambda q: [q, "负债率 预警"], top_k=3)
    hits2, trace2 = retriever.search("资产负债率", cfg, with_trace=True)
    assert trace2.rewritten == ["资产负债率", "负债率 预警"]


def test_retriever_reranker(retriever):
    cfg = RetrievalConfig(mode="bm25", reranker=phrase_boost_reranker, top_k=4)
    hits = retriever.search("营业收入", cfg)
    # 精确短语"营业收入"在 d2，应该被提前
    assert hits[0].chunk_id == 2


def test_retriever_empty_query(retriever):
    assert retriever.search("", RetrievalConfig()) == []


# ---------- Indexer（DB） ----------


def _seed_docs(db, gateway):
    d1 = ingest(db, gateway, "投资企业资产负债率超过75%应预警。\n营业收入下降需关注。".encode(), "制度.md")
    d2 = ingest(db, gateway, "AI Agent 的上下文工程与记忆管理。".encode(), "技术.md")
    return d1.id, d2.id


def test_indexer_build_persist_load(db, gateway):
    d1, d2 = _seed_docs(db, gateway)
    idx = Indexer(db, embedder=HashingEmbedder(dim=64), name="t1")
    stats = idx.build()
    assert stats["chunks"] >= 2 and stats["documents"] == 2
    row = db.query(RagIndex).filter(RagIndex.name == "t1").one()
    assert row.chunk_count == stats["chunks"] and row.embedder == "hashing-64"

    # 新实例 load 回来，检索结果一致
    idx2 = Indexer(db, embedder=HashingEmbedder(dim=64), name="t1")
    loaded = idx2.load()
    assert loaded["chunks"] == stats["chunks"]
    q = "资产负债率"
    assert [h.chunk_id for h in idx.retriever().search(q, RetrievalConfig(mode="bm25"))] == [
        h.chunk_id for h in idx2.retriever().search(q, RetrievalConfig(mode="bm25"))
    ]

    # embedder 换了 → load 返回 None
    idx3 = Indexer(db, embedder=HashingEmbedder(dim=128), name="t1")
    assert idx3.load() is None


def test_indexer_incremental_and_remove(db, gateway):
    d1, d2 = _seed_docs(db, gateway)
    idx = Indexer(db, embedder=HashingEmbedder(dim=64), name="t2")
    idx.index_document(d1)
    assert len(idx.meta) == len(db.get(Document, d1).chunks)
    n = idx.index_document(d2)
    assert n > 0 and len({m.document_id for m in idx.meta.values()}) == 2
    removed = idx.remove_document(d1)
    assert removed > 0 and all(m.document_id != d1 for m in idx.meta.values())
    # 不改 documents.status
    assert db.get(Document, d1).status != "indexed"


def test_indexer_build_on_empty(db):
    idx = Indexer(db, embedder=HashingEmbedder(dim=64), name="empty")
    assert idx.build()["chunks"] == 0


# ---------- service / Agent 工具 ----------


def test_search_service_returns_context(db, gateway):
    _seed_docs(db, gateway)
    r = rag_service.search(db, "资产负债率预警", top_k=3)
    assert r["hits"] and "context" in r and "citations" in r
    assert r["context"].startswith("[1] (")
    assert r["trace"]["mode"] == "hybrid" and r["index"]["chunks"] > 0
    assert r["hits"][0]["filename"].endswith(".md")


def test_rag_tools_in_default_registry(db, gateway):
    _seed_docs(db, gateway)
    reg = default_registry(db)
    assert {"search_knowledge", "list_knowledge"} <= set(reg.names())
    t = reg.get("search_knowledge")
    assert t.tags == {"rag", "knowledge"} and "检索" in t.schema()["description"]
    out = t.invoke({"query": "资产负债率"})
    assert out["hit_count"] > 0 and out["citations"][0]["ref"] == 1
    lk = reg.get("list_knowledge").invoke({})
    assert lk["indexed_documents"] == 2


# ---------- API ----------


def test_rag_api_build_search_compare(client, db, gateway):
    _seed_docs(db, gateway)
    r = client.post("/api/rag/index/build", json={})
    assert r.status_code == 200 and r.json()["chunks"] > 0
    assert client.get("/api/rag/index").json()["indexes"][0]["name"] == "default"

    r = client.post("/api/rag/search", json={"query": "资产负债率", "mode": "hybrid", "top_k": 2})
    assert r.status_code == 200
    assert len(r.json()["hits"]) <= 2 and r.json()["citations"]
    assert client.post("/api/rag/search", json={"query": "x", "mode": "bogus"}).status_code == 422

    r = client.post("/api/rag/compare", json={"query": "营业收入", "top_k": 3})
    body = r.json()
    assert set(body["results"]) == {"bm25", "vector", "hybrid"}
    assert body["results"]["bm25"]["hits"][0]["chunk_id"] == body["results"]["hybrid"]["hits"][0]["chunk_id"]
    assert "overlap" in body


def test_hashing_short_query_vs_long_doc_is_positive_and_discriminative():
    """回归：带符号 hashing 曾让短 query 对长 doc 的余弦为负。"""
    e = HashingEmbedder(dim=256)
    doc = (
        "投资企业风险预警制度。资产负债率超过75%的企业应列为高风险，须在季度报告中披露。"
        "营业收入同比下降超过20%的，应启动专项分析。"
    )
    rel = cosine(e.embed("资产负债率预警"), e.embed(doc))
    irr = cosine(e.embed("上下文预算分配"), e.embed(doc))
    assert rel > 0.2 and rel > 3 * irr


# ---------- 检索调用次数（V0.8 修复：解释分数不得重复触发检索） ----------


def _counting_retriever():
    """构造 Retriever，并给 bm25/vector 的 search 包上计数器。"""
    bm25, vec = BM25Index(), VectorIndex(HashingEmbedder(dim=128))
    meta = {}
    for i, (k, text) in enumerate(DOCS.items()):
        bm25.add(k, text)
        vec.add(k, text)
        meta[k] = ChunkMeta(id=i + 1, document_id=1, filename=f"{k}.md", content=text)
    counts = {"bm25": 0, "vector": 0}

    def wrap(obj, which):
        orig = obj.search

        def counted(*a, **kw):
            counts[which] += 1
            return orig(*a, **kw)

        obj.search = counted
        return obj

    r = Retriever(bm25=wrap(bm25, "bm25"), vector=wrap(vec, "vector"), meta=meta)
    return r, counts


@pytest.mark.parametrize(
    "mode,bm25_n,vector_n",
    [("bm25", 1, 0), ("vector", 0, 1), ("hybrid", 1, 1)],
)
def test_search_calls_each_channel_once(mode, bm25_n, vector_n):
    r, counts = _counting_retriever()
    hits, trace = r.search("资产负债率预警", RetrievalConfig(mode=mode), with_trace=True)
    assert counts == {"bm25": bm25_n, "vector": vector_n}
    # 命中仍带原始分数与来源
    if hits:
        assert hits[0].rank_scores
        assert hits[0].sources


def test_multi_query_rewrites_call_channels_once_per_query():
    r, counts = _counting_retriever()
    r.search("资产负债率", RetrievalConfig(mode="hybrid", query_rewriter=lambda q: [q, "负债率"]))
    assert counts == {"bm25": 2, "vector": 2}  # 每路每 query 一次，不再为解释分数重复检索


def test_unenabled_channel_never_called():
    r, counts = _counting_retriever()
    r.search("资产负债率", RetrievalConfig(mode="bm25"))
    assert counts["vector"] == 0
    r2, counts2 = _counting_retriever()
    r2.search("资产负债率", RetrievalConfig(mode="vector"))
    assert counts2["bm25"] == 0


def test_search_results_unchanged_after_dedup():
    """去重修复不得改变排序与分数语义：两次调用结果一致，且命中带原始分。"""
    r, _ = _counting_retriever()
    hits = r.search("资产负债率预警", RetrievalConfig(mode="hybrid", top_k=4))
    r2, _ = _counting_retriever()
    hits2 = r2.search("资产负债率预警", RetrievalConfig(mode="hybrid", top_k=4))
    assert [h.chunk_id for h in hits2] == [h.chunk_id for h in hits]
    assert all(h.rank_scores.get("bm25") is not None or h.rank_scores.get("vector") is not None for h in hits2)
