"""karpathy-llm-wiki 集成（LLM Wiki 场景）验收测试。

SKILL.md 契约（vendor，不修改）的三个操作在 CogniGraph 平台的实现：
- Ingest：来源存 raw/（不可变）→ LLM 分诊编译进 wiki/ → 更新 index/log
- Query：grep wiki + LLM 合成带引用回答（无密钥时检索层仍可用，如实降级）
- Lint：vendor check_evidence.py 机械验证 grounding 不变式（纯离线，零模型成本）

核心验收：Grounding 不变式——wiki 文章里每个承重字面量（数字/日期/引文）
必须在 raw/ 原文逐字存在。这是 karpathy-llm-wiki 的灵魂，lint 锁定它。
"""


import pytest

from app.wiki import service as wiki_svc
from app.wiki.store import WikiNotInitialized, WikiStore


@pytest.fixture
def store(tmp_path):
    return WikiStore(root=tmp_path)


# ---------- 初始化（目录协议） ----------


def test_init_creates_protocol_skeleton(store):
    """首次 Ingest 触发初始化：raw/ + wiki/ + index.md + log.md，只补缺不覆盖。"""
    store.ensure_initialized()
    assert (store.root / "raw" / ".gitkeep").exists()
    assert (store.root / "wiki" / ".gitkeep").exists()
    idx = store.root / "wiki" / "index.md"
    assert idx.exists() and "Knowledge Base Index" in idx.read_text(encoding="utf-8")
    log = store.root / "wiki" / "log.md"
    assert log.exists() and "Wiki Log" in log.read_text(encoding="utf-8")
    # 幂等：已存在的文件不覆盖
    idx.write_text("# Knowledge Base Index\n\n自定义内容", encoding="utf-8")
    store.ensure_initialized()
    assert "自定义内容" in idx.read_text(encoding="utf-8")


def test_query_lint_require_initialized(store):
    """Query/Lint 找不到 wiki 结构 → 明确提示先 ingest，不自动创建（SKILL.md 规定）。"""
    with pytest.raises(WikiNotInitialized, match="ingest"):
        store.assert_queryable()
    with pytest.raises(WikiNotInitialized, match="ingest"):
        store.assert_lintable()


# ---------- raw 保存（不可变 + 元数据） ----------


def test_save_raw_preserves_text_and_metadata(store):
    """raw 文件：原样保留来源文本，带 Source/Collected/Published 元数据头。"""
    store.ensure_initialized()
    path = store.save_raw(
        topic="machine-learning",
        slug="attention-mechanism-explained",
        content="Attention 机制的核心是 Q·K^T / sqrt(d_k)，其中 d_k=64。",
        source_url="https://example.com/attention",
        published="2026-01-15",
    )
    assert path == store.root / "raw" / "machine-learning" / "attention-mechanism-explained.md"
    text = path.read_text(encoding="utf-8")
    assert "> Source: https://example.com/attention" in text
    assert "> Published: 2026-01-15" in text
    assert "Q·K^T / sqrt(d_k)" in text
    # 同名冲突 → 数字后缀
    path2 = store.save_raw(
        topic="machine-learning", slug="attention-mechanism-explained", content="dup", source_url="x"
    )
    assert path2.name == "attention-mechanism-explained-2.md"


# ---------- Lint：grounding 校验（vendor 脚本，纯离线） ----------


def test_lint_grounding_via_vendor_script(store):
    """Grounding 不变式：文章中的承重字面量必须逐字存在于 raw/ 原文。
    vendor check_evidence.py 输出 JSON，service 解析为结构化报告。"""
    store.ensure_initialized()
    store.save_raw(
        topic="risk",
        slug="policy-doc",
        content="集团预警线为 75%。专项报告期限为 10 个工作日。发布日期 2026-10-01。",
        source_url="internal",
    )
    # 合规文章：所有字面量都在 raw 里
    store.save_article(
        topic="risk",
        filename="high-debt-warning.md",
        body=(
            "# 高负债预警\n\n"
            "> Raw: [policy](../../raw/risk/policy-doc.md)\n"
            "> Updated: 2026-10-02\n\n"
            "预警线是 75%。期限是 10 个工作日。\n"
        ),
    )
    # 违规文章：编造了 raw 里不存在的数字
    store.save_article(
        topic="risk",
        filename="fabricated.md",
        body=(
            "# 编造\n\n"
            "> Raw: [policy](../../raw/risk/policy-doc.md)\n"
            "> Updated: 2026-10-02\n\n"
            "预警线是 68.5%。\n"
        ),
    )
    report = wiki_svc.lint(store)
    # 结构化报告：违规文章报 68.5%（键为 topic/filename）
    assert report["n_articles"] == 2
    fabricated = report["articles"]["risk/fabricated.md"]
    assert any("68.5%" in s for s in fabricated["suspects"])
    assert not fabricated["evidence_errors"]  # Raw 链接可解析（错误只在数值造假）
    # 合规文章不在报告里（无 suspects 无 errors），从 missing_from_report 找到它
    assert "risk/high-debt-warning.md" in report["missing_from_report"]


def test_lint_catches_missing_raw_link(store):
    """Raw 链接指向不存在的文件 → evidence_errors（无法验证，须人工决定）。"""
    store.ensure_initialized()
    store.save_article(
        topic="risk",
        filename="dangling.md",
        body=(
            "# 悬空\n\n"
            "> Raw: [ghost](../../raw/risk/ghost.md)\n"
            "> Updated: 2026-10-02\n\n"
            "内容。\n"
        ),
    )
    report = wiki_svc.lint(store)
    assert report["articles"]["risk/dangling.md"]["evidence_errors"]


# ---------- Ingest：无密钥诚实降级 ----------


def test_ingest_without_model_honest_no_compile(store, monkeypatch):
    """无 LLM 密钥：raw 照存（不需要模型），编译记为 pending 并说明原因——
    不伪造文章，不假装编译过。"""
    from app.llm.router import NoModelAvailable

    store.ensure_initialized()
    result = store.ingest_no_model_fallback(
        topic="risk",
        slug="policy-doc",
        content="内容",
        source_url="internal",
        reason=NoModelAvailable("no key"),
    )
    assert result["raw_saved"]
    assert result["compile"] == "pending"
    assert "no key" in result["reason"]
    # wiki/ 里没有伪造的文章
    articles = list((store.root / "wiki").glob("*/*.md"))
    assert articles == []
    # log 记录了待编译状态
    log = (store.root / "wiki" / "log.md").read_text(encoding="utf-8")
    assert "pending" in log


# ---------- API ----------


def test_wiki_api_roundtrip(client, tmp_path, monkeypatch):
    """API 层：未初始化 query 409 → ingest 初始化 → lint 返回报告 → articles 可浏览。"""
    # conftest 已把 CG_DATA_DIR 指向测试临时目录；wiki root = data_dir/wiki
    # 未初始化：query 409（提示先 ingest）
    resp = client.post("/api/wiki/query", json={"question": "高风险判定标准"})
    assert resp.status_code == 409

    # ingest 初始化目录协议（无密钥：raw 照存，编译 pending）
    resp = client.post(
        "/api/wiki/ingest",
        json={
            "topic": "risk",
            "slug": "policy-doc",
            "content": "预警线为 75%。",
            "source_url": "internal",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["raw_saved"]
    assert body["compile"] in ("pending", "done")

    # lint 纯离线可跑
    resp = client.post("/api/wiki/lint")
    assert resp.status_code == 200
    assert resp.json()["n_articles"] >= 0

    # articles 浏览
    resp = client.get("/api/wiki/articles")
    assert resp.status_code == 200
    assert resp.json()["initialized"] is True


def test_wiki_query_honest_degradation(client):
    """无密钥链路：ingest 只存 raw（编译 pending），query 在空 wiki 上如实报告无内容——
    不用 raw 冒充已编译知识，也不做假回答。"""
    resp = client.post(
        "/api/wiki/ingest",
        json={"topic": "risk", "slug": "solar-q3", "content": "晨曦新能源资产负债率 78.0%。", "source_url": "t"},
    )
    body = resp.json()
    # 无密钥：raw 照存，编译 pending（不伪造文章）
    assert body["compile"] == "pending"

    resp = client.post("/api/wiki/query", json={"question": "晨曦新能源的资产负债率是多少"})
    assert resp.status_code == 200
    q = resp.json()
    # wiki/ 为空（没有已编译文章）→ 如实报告，不用 raw 冒充
    assert q["hits"] == [] and q["synthesized"] is False
    assert "未检索到" in q["note"]
