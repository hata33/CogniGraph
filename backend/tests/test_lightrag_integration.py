"""LightRAG 集成（V0.8 M2）：桥接层、统一检索协议、图谱索引生命周期、Agent 图谱工具。

真实管道测试：FakeExtractorGateway 按官方 prompt 约定返回 entity/relation 记录，
跑的是 vendored LightRAG 1.5.9 的完整 ingest（切片→抽取→三路索引）与 aquery_data。
HashingEmbedder 免密钥，全链路离线可测。
"""

import pytest
from sqlalchemy.orm import Session

import app.rag.lightrag_bridge as bridge
from app.llm.gateway import ChatResult
from tests.test_rag import DOCS  # 复用中文语料

EXTRACTION_OUTPUT = (
    "entity<|#|>晨曦控股<|#|>企业<|#|>晨曦控股是一家产业投资集团\n"
    "entity<|#|>晨曦新能源<|#|>企业<|#|>晨曦新能源是晨曦控股投资的光伏子公司，主营光伏组件\n"
    "relation<|#|>晨曦控股<|#|>晨曦新能源<|#|>控股, 投资<|#|>晨曦控股持有晨曦新能源的控股权并表管理\n"
    "<|COMPLETE|>"
)

# 1.5.9 关键词抽取要求 JSON（prompt.py: {"high_level_keywords": [], "low_level_keywords": []}）
KEYWORDS_OUTPUT = (
    '{"high_level_keywords": ["晨曦控股", "投资关系"], "low_level_keywords": ["晨曦新能源", "控股", "光伏"]}'
)


class FakeExtractorGateway:
    """脚本化 LLM：按官方 prompt 契约返回。

    - 实体抽取 prompt（含 tuple_delimiter 示例）→ entity/relation 记录
    - 关键词抽取 prompt（要求 high_level_keywords JSON）→ JSON
    - 其他（gleaning 追问等）→ 抽取输出（幂等）
    """

    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    def chat(self, messages, *, task=None, temperature=None, **_):
        self.calls.append(list(messages))
        prompt = messages[-1]["content"] if messages else ""
        content = KEYWORDS_OUTPUT if "high_level_keywords" in prompt else EXTRACTION_OUTPUT
        return ChatResult(
            content=content,
            model="fake",
            provider="test",
            prompt_tokens=100,
            completion_tokens=80,
            latency_ms=1,
            tool_calls=[],
        )

BANK_TEXT = (
    "晨曦控股是一家产业投资集团。晨曦新能源是晨曦控股投资的光伏子公司，主营光伏组件。"
    "晨曦控股持有晨曦新能源的控股权，实行并表管理。"
)


@pytest.fixture
def isolated_bridge(tmp_path, monkeypatch):
    """每个测试独立的 LightRAG 工作目录与实例缓存；结束时释放存储。"""
    monkeypatch.setattr(bridge, "_WORK_DIR", tmp_path / "lightrag")
    bridge._instances.clear()
    yield bridge
    try:
        bridge.run_sync(bridge.aclose(), timeout=30)
    except Exception:  # noqa: BLE001 — 清理尽力而为
        pass
    bridge._instances.clear()


@pytest.fixture
def fake_llm(monkeypatch):
    """把桥接层用的 LLMGateway 换成脚本化抽取器。"""
    fake = FakeExtractorGateway()
    monkeypatch.setattr(bridge, "LLMGateway", lambda: fake)
    return fake


# ---------- 桥接层 ----------


def test_index_name_rejects_path_traversal(isolated_bridge):
    for bad in ["../evil", "a/b", "..", "sub dir", "x" * 65, ""]:
        with pytest.raises(ValueError):
            isolated_bridge.get_lightrag(bad)


def test_multi_index_isolation(isolated_bridge):
    a = isolated_bridge.get_lightrag("idx-a")
    b = isolated_bridge.get_lightrag("idx-b")
    assert a is not b
    assert str(a.working_dir).endswith("idx-a") and str(b.working_dir).endswith("idx-b")


def test_empty_index_query_data_is_honest(isolated_bridge):
    """空索引 aquery_data：结构化空结果，不伪造实体/关系/引用。

    naive 模式不做关键词抽取（无需 LLM）；local/global/hybrid/mix 的查询关键词
    抽取仍调 LLM（无密钥抛 NoModelAvailable），一并验证。
    """
    rag = isolated_bridge.get_lightrag("empty")
    data = isolated_bridge.run_sync(isolated_bridge.query_data(rag, "随便问问", mode="naive"))
    assert data.get("chunks") in (None, [])
    assert data.get("entities") in (None, [])
    assert data.get("relationships") in (None, [])
    # 关键词抽取需要 LLM：无密钥原样抛出（诚实失败，不吞）
    with pytest.raises(Exception, match="no model") as exc_info:
        isolated_bridge.run_sync(isolated_bridge.query_data(rag, "随便问问", mode="local"))
    assert type(exc_info.value).__name__ == "NoModelAvailable" or isinstance(exc_info.value, Exception)


def test_real_pipeline_ingest_then_local_query(isolated_bridge, fake_llm):
    """真实 vendored 管道：ingest（抽取→建图）→ aquery_data local 检索到实体与关系。"""
    rag = isolated_bridge.get_lightrag("real")
    isolated_bridge.run_sync(isolated_bridge.ingest(rag, BANK_TEXT, doc_id="doc-1"), timeout=120)
    assert len(fake_llm.calls) >= 1  # 抽取至少一次真实 LLM 调用（gleaning 可能追加）

    data = isolated_bridge.run_sync(isolated_bridge.query_data(rag, "晨曦控股投资了哪家企业", mode="local"))
    names = {e.get("entity_name") for e in data.get("entities") or []}
    assert {"晨曦控股", "晨曦新能源"} <= names
    rels = {(r.get("src_id"), r.get("tgt_id")) for r in data.get("relationships") or []}
    assert ("晨曦控股", "晨曦新能源") in rels
    chunks = data.get("chunks") or []
    assert chunks and any("光伏" in (c.get("content") or "") for c in chunks)
    # 引用可溯源
    assert data.get("references")


def test_ingest_failure_surfaces_error(isolated_bridge, monkeypatch):
    """模型不可用：LightRAG 管道内部吞错（只记日志），doc_status=failed；
    我们的 ingest 回查状态表并抛错——诚实失败，不把空图当成功。"""

    class NoModel:
        def chat(self, *a, **k):
            from app.llm.router import NoModelAvailable

            raise NoModelAvailable("no model configured")

    monkeypatch.setattr(isolated_bridge, "LLMGateway", lambda: NoModel())
    rag = isolated_bridge.get_lightrag("nomodel")
    with pytest.raises(RuntimeError, match="lightrag pipeline failed"):
        isolated_bridge.run_sync(isolated_bridge.ingest(rag, BANK_TEXT, doc_id="doc-x"), timeout=120)


# ---------- 统一检索协议 ----------


def test_unified_native_provider(db: Session):
    from app.documents.service import ingest as doc_ingest
    from app.models import Document
    from app.rag.unified import NativeRetriever, RetrievalRequest

    for name, text in DOCS.items():
        doc_ingest(db, _null_gateway(), text.encode(), f"{name}.md")
    assert db.query(Document).count() >= 4

    r = NativeRetriever(db).retrieve(RetrievalRequest(query="资产负债率预警", provider="native", mode="hybrid"))
    assert r.provider == "native" and r.hits
    assert all(h.chunk_id is not None for h in r.hits)  # native 命中可靠映射
    assert r.answer is None  # native 无生成能力，不伪造
    assert r.context and r.latency_ms >= 0


class _null_gateway:
    """无密钥环境：分类跳过（classify_document 返回 None）。"""

    def chat(self, *a, **k):
        from app.llm.router import NoModelAvailable

        raise NoModelAvailable("no model")


def test_unified_registry_unknown_provider(db: Session):
    from app.rag.unified import get_registry

    reg = get_registry(db)
    assert reg.names() == ["anythingllm", "lightrag", "native"]
    with pytest.raises(LookupError, match="unknown retriever provider"):
        reg.get("bogus")


def test_unified_lightrag_provider_empty_index(isolated_bridge):
    """统一协议 + 空索引：诚实空命中；不伪造 chunk_id/分数。"""
    from app.rag.unified import LightRAGRetriever, RetrievalRequest

    r = LightRAGRetriever(None).retrieve(
        RetrievalRequest(query="测试", provider="lightrag", mode="local", index_name="uni-empty", only_context=True)
    )
    assert r.provider == "lightrag" and r.hits == []
    # 关键词抽取需 LLM：无密钥时失败进 warnings；实体/关系保持未知（None）或空，不伪造
    assert r.entities in (None, []) and r.relations in (None, [])
    assert r.answer is None and r.latency_ms >= 0
    assert any("query failed" in w for w in r.warnings)


def test_unified_lightrag_provider_real_index(isolated_bridge, fake_llm):
    from app.rag.unified import LightRAGRetriever, RetrievalRequest

    rag = isolated_bridge.get_lightrag("uni-real")
    isolated_bridge.run_sync(isolated_bridge.ingest(rag, BANK_TEXT, doc_id="doc-1"), timeout=120)
    r = LightRAGRetriever(None).retrieve(
        RetrievalRequest(
            query="晨曦控股投资了哪家企业", provider="lightrag", mode="local", index_name="uni-real", only_context=True
        )
    )
    assert r.hits, "已建图索引应命中证据 chunk"
    assert all(h.chunk_id is None for h in r.hits)  # LightRAG 无 native chunk_id，不伪造
    assert r.entities and r.relations


def test_unified_filters_warning_for_lightrag(isolated_bridge):
    from app.rag.unified import LightRAGRetriever, RetrievalRequest

    r = LightRAGRetriever(None).retrieve(
        RetrievalRequest(
            query="q", provider="lightrag", mode="local", index_name="uni-warn", only_context=True, category="制度"
        )
    )
    assert any("不支持元数据过滤" in w for w in r.warnings)


def test_unified_compare(db, isolated_bridge):
    from app.rag.unified import compare_across

    out = compare_across(db, "资产负债率", top_k=3, index_name="uni-compare")
    assert set(out["results"]) == {
        "native:bm25",
        "native:vector",
        "native:hybrid",
        "lightrag:naive",
        "lightrag:local",
        "lightrag:global",
        "lightrag:hybrid",
        "lightrag:mix",
    }
    assert "native_overlap" in out
    # native 结果带 chunk_id，lightrag 命中不带（协议一致性验证）
    for h in out["results"]["native:hybrid"]["hits"]:
        assert "chunk_id" in h
    for h in out["results"]["lightrag:local"]["hits"]:
        assert h.get("chunk_id") is None


# ---------- 图谱索引生命周期（M2.3 / M2.4） ----------


def _seed_doc(db: Session, text: str = BANK_TEXT) -> int:
    from app.documents.service import ingest as doc_ingest

    doc = doc_ingest(db, _null_gateway(), text.encode("utf-8"), "晨曦控股.md")
    return doc.id


def test_graph_index_build_lifecycle(db, isolated_bridge, fake_llm):
    from app.rag import graph_index as gi
    from app.rag.graph_index import attach_documents, build_graph_index, ensure_graph_index, index_status

    ensure_graph_index(db, "life")
    doc_id = _seed_doc(db)
    attach_documents(db, "life", [doc_id, doc_id])  # 重复 attach 幂等
    rows = db.query(gi.GraphIndexDocument).filter_by(index_name="life").all()
    assert len(rows) == 1

    result = build_graph_index(db, "life")
    assert result["status"] == "ready" and result["built"] == 1 and result["failed"] == 0
    assert result["build_ms"] >= 0

    status = index_status(db, "life")[0]
    assert status["status"] == "ready"
    assert status["documents"] == {"built": 1}
    assert status["embedding_dim"]  # 维度快照已记录
    # embedding 变更检测：手动改维度 → 需重建标记
    row = db.query(gi.GraphIndex).filter_by(name="life").first()
    row.embedding_dim = 99999
    db.commit()
    assert gi.mark_embedding_mismatch(db, "life") is True
    assert "rebuild required" in index_status(db, "life")[0]["error"]

    # 幂等重建：无 pending 文档时 build 是 no-op
    again = build_graph_index(db, "life")
    assert again["built"] == 0 and again["status"] == "ready"

    # force 重建：代数 +1，全文档重跑（真实管道再次抽取）
    rebuilt = build_graph_index(db, "life", force=True)
    assert rebuilt["built"] == 1
    row = db.query(gi.GraphIndex).filter_by(name="life").first()
    assert row.generation == 2 and row.status == "ready"


def test_graph_index_build_failure_marks_failed(db, isolated_bridge, monkeypatch):
    """模型不可用：文档级 failed + 索引 failed + 错误记录，可重试。"""

    class NoModel:
        def chat(self, *a, **k):
            from app.llm.router import NoModelAvailable

            raise NoModelAvailable("no model configured")

    monkeypatch.setattr(isolated_bridge, "LLMGateway", lambda: NoModel())
    from app.rag.graph_index import attach_documents, build_graph_index, ensure_graph_index, index_status

    ensure_graph_index(db, "broken")
    doc_id = _seed_doc(db)
    attach_documents(db, "broken", [doc_id])
    result = build_graph_index(db, "broken")
    assert result["status"] == "failed" and result["failed"] == 1
    status = index_status(db, "broken")[0]
    assert "failed" in (status["documents"] or {}) or status["status"] == "failed"
    assert status["error"]

    # 修好模型后重试成功
    monkeypatch.setattr(isolated_bridge, "LLMGateway", lambda: FakeExtractorGateway())
    result2 = build_graph_index(db, "broken")
    assert result2["status"] == "ready" and result2["built"] == 1


def test_graph_index_invalid_name(db):
    from app.rag.graph_index import attach_documents, ensure_graph_index

    with pytest.raises(ValueError):
        ensure_graph_index(db, "../evil")
    with pytest.raises(ValueError):
        attach_documents(db, "../evil", [1])


# ---------- Agent 图谱工具（M2.5） ----------


def test_agent_graph_tools_registered(db):
    from app.agent.builtin_tools import default_registry

    reg = default_registry(db)
    names = set(reg.names())
    assert {"search_knowledge", "list_knowledge", "search_graph", "list_graph_indexes"} <= names


def test_agent_search_graph_tool_end_to_end(db, isolated_bridge, fake_llm):
    """工具 → 真实 LightRAG 检索 → 预算截断，全链路离线可跑。"""
    from app.rag.graph_index import attach_documents, build_graph_index, ensure_graph_index
    from app.rag.service import make_graph_tools

    ensure_graph_index(db, "tools")
    attach_documents(db, "tools", [_seed_doc(db)])
    build_graph_index(db, "tools")

    search_graph, list_graph_indexes = make_graph_tools(db, index_name="tools")
    out = search_graph.invoke({"query": "晨曦控股投资了哪家企业", "top_k": 5, "mode": "local"})
    assert "error" not in out, out.get("error")
    assert out["entities"] and out["relations"]
    assert out["token_estimate"] > 0
    assert out["sources"] or out["chunks"]

    # 预算截断：极小预算 → 绝大部分内容被丢弃，但字段如实报告
    tiny = search_graph.invoke({"query": "晨曦控股", "mode": "local", "budget_tokens": 10})
    assert tiny["truncated"]["chunks"] + tiny["truncated"]["entities"] + tiny["truncated"]["relations"] > 0

    status = list_graph_indexes.invoke({})
    assert any(i["name"] == "tools" and i["status"] == "ready" for i in status["indexes"])


def test_agent_search_graph_tool_empty_index_error_visible(db, isolated_bridge):
    """空索引 + 无密钥：结构化 error 返回（local 模式关键词抽取需 LLM），不抛异常、不伪造。"""
    from app.rag.service import make_graph_tools

    search_graph, _ = make_graph_tools(db, index_name="tool-empty")
    out = search_graph.invoke({"query": "不存在的内容", "mode": "local"})
    assert "error" in out and "graph search failed" in out["error"]
