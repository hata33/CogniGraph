"""V0.9.1 评估可信度回归：四态在 Case/实验聚合层必须正确传播。

审查发现的 P0 缺陷：
1. skipped/error 指标 → Score.passed=None → 聚合时 `None is not False` 为 True
   → 整个 Case 被判通过。无密钥环境下所有 LLM 指标 skipped 时 pass_rate 虚高。
2. 实验 pass_rate 把"评估器没跑"和"真的通过"混为一谈。
"""

import pytest

from app.evaluation.providers.base import EvaluationSample
from app.evaluation.runner import run_experiment
from app.evaluation.schemas import Case, Dataset, EvaluatorSpec, ExperimentConfig, Score


class _StubTarget:
    """恒定输出目标：隔离 Target 行为，只测评估聚合语义。"""

    def __init__(self, output="测试输出"):
        self.output = output

    def run(self, case_input):
        from app.evaluation.targets import TargetOutput

        return TargetOutput(output=self.output, trace={}, latency_ms=1)


def _dataset(n=3):
    return Dataset(
        id="t",
        name="t",
        cases=[Case(id=f"c{i}", input=f"问题{i}", expected="期望") for i in range(n)],
    )


class _Config(ExperimentConfig):
    pass


def _run_with_scores(score_fn, n=3):
    """注入 score 覆盖 + 替换 target 构建：绕过注册表直接控制评分与目标行为。"""
    import app.evaluation.runner as runner_mod

    original_score = runner_mod._score_case
    original_create = runner_mod.create_target
    runner_mod._score_case = lambda config, case, out, provider_exec: score_fn(case, out)
    runner_mod.create_target = lambda t, db, cfg_: _StubTarget()
    try:
        cfg = ExperimentConfig(
            target_type="rag_qa",
            target_config={},
            # 指标选 contains（矩阵允许所有目标），评分行为被注入覆盖
            evaluators=[EvaluatorSpec(type="contains", params={})],
        )
        return run_experiment(None, _dataset(n), cfg)
    finally:
        runner_mod._score_case = original_score
        runner_mod.create_target = original_create


# ---------- 缺陷一复现与修复验证 ----------


def test_all_skipped_scores_must_not_pass_case():
    """全部指标 skipped → Case 不得通过；pass_rate 不得虚高。"""

    def all_skipped(case, out):
        return [Score("faithfulness", 0.0, {"status": "skipped", "skipped": "no model"}, passed=None)]

    res = _run_with_scores(all_skipped)
    # 修复前：3/3 passed=True → pass_rate=1.0（虚高）
    assert res.n_passed == 0, "全部 skipped 的 case 不能计为通过"
    assert res.pass_rate == 0.0
    # 覆盖率与跳过率如实报告（V0.9.1 新口径）
    assert res.n_skipped == 3 and res.skipped_rate == 1.0
    assert res.eval_coverage == 0.0  # 有效评估（passed+failed）为 0
    # 有效评估数为 0 时通过率应显示为不可用（None），而不是 0.0 冒充"测了全挂"
    assert res.valid_pass_rate is None


def test_all_error_scores_must_not_pass_case():
    """全部指标 error → Case 不得通过；错误独立计数。"""

    def all_error(case, out):
        return [Score("faithfulness", 0.0, {"status": "error", "error": "boom"}, passed=None)]

    res = _run_with_scores(all_error)
    assert res.n_passed == 0 and res.n_error == 3
    assert res.error_rate == 1.0
    assert res.valid_pass_rate is None


def test_mixed_status_aggregation():
    """混合状态：1 passed + 1 skipped + 1 error 的聚合口径。"""

    def mixed(case, out):
        i = int(case.id[1:])
        if i == 0:
            return [
                Score("a", 1.0, {"status": "passed"}, passed=True),
                Score("b", 0.5, {"status": "skipped"}, passed=None),
            ]
        if i == 1:
            return [Score("a", 0.2, {"status": "failed"}, passed=False)]
        return [Score("a", 0.0, {"status": "error"}, passed=None)]

    res = _run_with_scores(mixed, n=3)
    # case0：有有效 passed、无 failed → 通过；case1 failed → 不通过；case2 error → 不通过
    assert res.n_passed == 1 and res.n_failed == 1 and res.n_error == 1
    # 有效评估（passed+failed case）= 2；有效通过率 = 1/2
    assert res.eval_coverage == pytest.approx(2 / 3)
    assert res.valid_pass_rate == pytest.approx(0.5)


def test_skipped_only_for_some_cases_counts_others():
    """部分 case 有有效评估：有效通过率只统计有效部分。"""

    def partial(case, out):
        i = int(case.id[1:])
        if i == 2:
            return [Score("a", 0.0, {"status": "skipped"}, passed=None)]
        return [Score("a", 1.0, {"status": "passed"}, passed=True)]

    res = _run_with_scores(partial, n=3)
    assert res.n_passed == 2 and res.n_skipped == 1
    assert res.valid_pass_rate == 1.0  # 有效评估的 2 个全部通过
    assert res.skipped_rate == pytest.approx(1 / 3)


# ---------- 负样本：评估器必须能识别错误 ----------


def test_native_contains_rejects_wrong_company_same_number():
    """审查问题二的修复验证：错误企业的相同数值不能命中证据级评估。"""
    from app.evaluation.evaluators import create_evaluator

    case = Case(
        id="fact-001",
        input="晨曦控股持有晨曦新能源的股权比例是多少？",
        expected="65%",
        metadata={
            "expected_document_ids": ["01-chenxi-holding-overview.md"],
            "expected_evidence": "晨曦新能源有限公司（chenxi-solar）：持股比例 65%，主业为光伏组件制造。",
        },
    )

    # 证据级评估器：错误企业的检索结果必须不通过
    evidence = create_evaluator("evidence_recall")
    wrong = evidence.score(case, None, trace={"hits": [{"content": "unrelated company 65% ownership"}]})
    assert wrong.passed is False, "错误企业的相同数值不能命中证据召回"

    # 正确证据必须通过
    correct = evidence.score(
        case,
        None,
        trace={"hits": [{"content": "晨曦新能源有限公司（chenxi-solar）：持股比例 65%，主业为光伏组件制造。"}]},
    )
    assert correct.passed is True and correct.value == 1.0


def test_document_recall_rejects_wrong_document():
    """文档级召回：召回错误文档不能算命中期望文档。"""
    from app.evaluation.evaluators import create_evaluator

    doc_ev = create_evaluator("document_recall")
    case = Case(
        id="x",
        input="问",
        expected="答",
        metadata={"expected_document_ids": ["01-chenxi-holding-overview.md"]},
    )
    # 命中了另一份文档 → 不通过
    wrong = doc_ev.score(case, None, trace={"hits": [{"filename": "09-group-guarantee-ledger.md"}]})
    assert wrong.passed is False
    # 命中期望文档 → 通过
    ok = doc_ev.score(case, None, trace={"hits": [{"filename": "01-chenxi-holding-overview.md"}]})
    assert ok.passed is True and ok.value == 1.0
    # 多份命中含期望 → 通过（Recall 语义：期望都在即可）
    multi = doc_ev.score(
        case,
        None,
        trace={"hits": [{"filename": "01-chenxi-holding-overview.md"}, {"filename": "09-group-guarantee-ledger.md"}]},
    )
    assert multi.passed is True
    # lightrag 风格 file_path 来源也能比对
    lr = doc_ev.score(case, None, trace={"hits": [{"file_path": "doc-1/01-chenxi-holding-overview.md"}]})
    assert lr.value == 1.0
    # 无 metadata → skipped
    no_meta = doc_ev.score(Case(id="y", input="q", expected=None), None, trace={"hits": [{"filename": "x"}]})
    assert no_meta.passed is None


def test_native_tool_correctness_detects_wrong_tools():
    """负样本：错误工具调用必须被打分识别（不是恒 1.0）。"""
    from app.evaluation.evaluators import create_evaluator

    ev = create_evaluator("tool_correctness", {"expected_tools": ["search_graph"]})
    trace = {"events": [{"type": "tool_called", "data": {"tool": "search_knowledge"}}]}
    case = Case(id="x", input="查担保关系", expected=None)
    s = ev.score(case, None, trace=trace)
    assert s.value < 1.0 and s.passed is False  # 错误工具 → 未通过

    # 遗漏调用
    ev2 = create_evaluator("tool_correctness", {"expected_tools": ["search_graph", "calculator"]})
    trace2 = {"events": [{"type": "tool_called", "data": {"tool": "search_graph"}}]}
    s2 = ev2.score(case, None, trace=trace2)
    assert s2.value < 1.0 and s2.passed is False

    # 完全正确
    ev3 = create_evaluator("tool_correctness", {"expected_tools": ["search_graph"]})
    trace3 = {"events": [{"type": "tool_called", "data": {"tool": "search_graph"}}]}
    s3 = ev3.score(case, None, trace=trace3)
    assert s3.value == 1.0 and s3.passed is True


def test_deepeval_faithfulness_negative_sample():
    """负样本：与上下文矛盾的回答，DeepEval 官方 faithfulness 必须给出低分/失败。"""
    from app.evaluation.providers import evaluate_with

    sample = EvaluationSample(
        input="晨曦新能源的资产负债率是多少？",
        actual_output="晨曦新能源的资产负债率是 12%，非常健康。",  # 与上下文矛盾
        retrieval_context=["资产负债率升至 78.0%，已超过集团 75% 的高风险预警线。"],
    )
    r = evaluate_with("deepeval", "faithfulness", sample, params={"threshold": 0.5})
    # 无密钥：skipped 如实；有密钥：矛盾回答必须 failed。两条路径都不允许 passed。
    assert r.status != "passed", "矛盾回答不能通过忠实度检查"


# ---------- V0.9.1 P0-3：Target × 指标适用范围 ----------


def test_metric_target_matrix_blocks_retrieval_faithfulness():
    """审查问题五复现：rag（检索）目标配 faithfulness 必须被前置拦截。"""
    from app.evaluation.schemas import Case, Dataset, EvaluatorSpec, ExperimentConfig

    cfg = ExperimentConfig(
        target_type="rag",
        target_config={"mode": "hybrid"},
        evaluators=[EvaluatorSpec(type="faithfulness", params={})],
    )
    with pytest.raises(ValueError, match="not applicable"):
        run_experiment(None, Dataset(id="t", name="t", cases=[Case(id="c", input="q", expected="e")]), cfg)


def test_metric_target_matrix_allows_valid_combos():
    from app.evaluation.targets import validate_metric_target

    assert validate_metric_target("rag", "ranking") == []
    assert validate_metric_target("rag", "evidence_recall") == []
    assert validate_metric_target("rag_qa", "faithfulness") == []
    assert validate_metric_target("agent", "tool_correctness") == []
    assert validate_metric_target("unified", "document_recall") == []
    # 反向：问答指标不给纯检索目标；行为指标不给非 Agent
    assert validate_metric_target("rag", "faithfulness")
    assert validate_metric_target("rag_qa", "tool_correctness")
    assert validate_metric_target("rag", "trajectory")


def test_rag_qa_target_requires_model_and_produces_answer_trace(db):
    """RagQATarget：无模型密钥 → TargetError（诚实失败）；接口形状正确。"""
    from app.evaluation.targets import RagQATarget, TargetError

    t = RagQATarget(db, {"mode": "hybrid"})
    with pytest.raises(TargetError, match="requires a model"):
        t.run("测试问题")


def test_rag_qa_target_with_fake_gateway(db, monkeypatch):
    """有模型（脚本化）：检索→生成→answer 文本可被 faithfulness 评估。"""
    import app.api.routes.llm as llm_route
    from app.evaluation.targets import RagQATarget
    from app.llm.gateway import ChatResult

    class FakeQA:
        def chat(self, messages, *, task=None, temperature=None, **_):
            return ChatResult(
                content="晨曦控股持有晨曦新能源 65% 股权 [1]。",
                model="fake", provider="test", prompt_tokens=50, completion_tokens=20,
                latency_ms=1, tool_calls=[],
            )

    monkeypatch.setattr(llm_route, "get_gateway", lambda: FakeQA())
    t = RagQATarget(db, {"mode": "hybrid", "top_k": 3})
    out = t.run("晨曦控股持有晨曦新能源的股权比例是多少？")
    assert "65%" in out.output
    # trace 结构完整：hits（可为空——空索引诚实空）+ answer_model
    assert isinstance(out.trace["hits"], list)
    assert out.trace["answer_model"] == "fake"
