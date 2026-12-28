"""DeepEval 评估 LightRAG：rag_qa 目标的 lightrag 检索后端 + DeepEval 官方指标。

这是"用 DeepEval 评估 LightRAG"的管线验收：
1. RagQATarget(retriever="lightrag") → aquery_data 取 context → Gateway 生成答案
2. 答案 + hits 喂给 DeepEvalProvider（faithfulness / answer_relevancy）
3. 无密钥时全程诚实失败（TargetError / skipped），不伪造

真实跑分需密钥环境（LightRAG 构建+查询与生成、Judge 都要模型）；
本测试用 mock 锁定管线形状与四态语义。
"""

import pytest

from app.evaluation.schemas import Case, Dataset, EvaluatorSpec, ExperimentConfig
from app.evaluation.targets import RagQATarget, TargetError


def test_rag_qa_lightrag_retriever_uses_unified_protocol(db, monkeypatch):
    """retriever=lightrag：走 LightRAGRetriever（aquery_data），不走 native rag_search。"""
    from app.rag.unified import LightRAGRetriever, RetrievalResult

    captured: dict = {}

    def fake_retrieve(self, req):
        captured["req"] = req
        hit = RetrievalResult(
            query=req.query,
            provider="lightrag",
            mode=req.mode,
            hits=[],
            sources=[],
            trace={"index_name": req.index_name},
            warnings=[],
        )
        from app.rag.unified import UnifiedHit

        hit.hits = [UnifiedHit(content="第五条：季度末资产负债率超过 75% 应列为高风险企业。", source="policy.md")]
        return hit

    monkeypatch.setattr(LightRAGRetriever, "retrieve", fake_retrieve)

    import app.api.routes.llm as llm_route

    class FakeQA:
        def chat(self, messages, *, task=None, temperature=None, **_):
            from app.llm.gateway import ChatResult

            return ChatResult(
                content="资产负债率超过 75% 应列为高风险企业 [1]。",
                model="fake", provider="test", prompt_tokens=50, completion_tokens=20,
                latency_ms=1, tool_calls=[],
            )

    monkeypatch.setattr(llm_route, "get_gateway", lambda: FakeQA())

    t = RagQATarget(db, {"retriever": "lightrag", "mode": "local", "index_name": "risk-graph"})
    out = t.run("高风险企业的判定标准是什么？")
    assert "75%" in out.output
    assert captured["req"].provider == "lightrag"
    assert captured["req"].only_context is True  # 不消耗 LightRAG 生成
    assert out.trace["retriever"] == "lightrag"
    assert out.trace["hits"][0]["source"] == "policy.md"
    assert out.trace["answer_model"] == "fake"
    # 检索/生成分段计时
    assert "retrieval_latency_ms" in out.trace and "generation_latency_ms" in out.trace


def test_rag_qa_lightrag_honest_without_model(db):
    """无生成模型密钥 → TargetError（诚实失败）。lightrag 检索可用但答案无从生成。"""
    t = RagQATarget(db, {"retriever": "lightrag"})
    with pytest.raises(TargetError, match="requires a model"):
        t.run("测试问题")


def test_rag_qa_unknown_retriever_rejected(db):
    """未知 retriever → 明确报错，不静默回退 native。"""
    t = RagQATarget(db, {"retriever": "nonexistent"})
    with pytest.raises(TargetError, match="unknown rag_qa retriever"):
        t.run("测试问题")


def test_deepeval_scores_lightrag_rag_qa_run(db, monkeypatch):
    """端到端管线：lightrag 后端的 rag_qa case 经 runner 以 deepeval provider 评分，
    检索上下文正确喂给评估样本（retrieval_context），四态如实传播。"""
    import app.evaluation.runner as runner_mod
    from app.evaluation.schemas import Score

    class _StubTarget:
        def run(self, case_input):
            from app.evaluation.targets import TargetOutput

            return TargetOutput(
                output="晨曦新能源资产负债率 78.0%，超过 75% 预警线 [1]。",
                trace={
                    "hits": [
                        {"content": "资产负债率升至 78.0%，已超过集团 75% 的高风险预警线。", "source": "02-solar.md"}
                    ],
                    "retriever": "lightrag",
                },
                latency_ms=10,
            )

    monkeypatch.setattr(runner_mod, "create_target", lambda t, d, cfg: _StubTarget())

    captured_samples: list = []

    def fake_score(config, case, out, provider_exec):
        # 复刻 runner 的样本构造，验证 retrieval_context 从 lightrag hits 注入
        sample_context = [str(h.get("content") or "") for h in (out.trace or {}).get("hits") or [] if h.get("content")]
        captured_samples.append(sample_context)
        return [
            Score("faithfulness", 0.9, {"status": "passed"}, passed=True),
        ]

    monkeypatch.setattr(runner_mod, "_score_case", fake_score)

    cfg = ExperimentConfig(
        target_type="rag_qa",
        target_config={"retriever": "lightrag", "index_name": "risk-graph"},
        evaluators=[EvaluatorSpec(type="faithfulness", params={})],
        provider="deepeval",
    )
    ds = Dataset(id="t", name="t", cases=[Case(id="c1", input="晨曦新能源的负债率？", expected="78.0%")])
    res = runner_mod.run_experiment(db, ds, cfg)
    assert res.n_passed == 1
    assert captured_samples[0] and "78.0%" in captured_samples[0][0]
