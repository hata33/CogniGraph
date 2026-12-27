"""DeepEval Provider（V0.8 M3）：官方框架接入、Judge Model 适配、四态语义、对照协议。

核心约束：默认测试不消耗真实模型费用。LLM 依赖指标走两条路径：
- 真实调用但无密钥 → skipped（不冒充通过）；
- 注入脚本化 Gateway → 官方指标走通完整管道（TestCase 转换 → 官方 prompt →
  官方解析 → 官方打分公式），验证"真调了 DeepEval"而不是名字模拟。
"""

import pytest

from app.evaluation.providers import (
    STATUS_ERROR,
    STATUS_PASSED,
    STATUS_SKIPPED,
    EvaluationSample,
    evaluate_with,
    get_provider,
    list_providers,
)
from app.evaluation.providers.deepeval_model import GatewayJudgeModel
from app.llm.gateway import ChatResult


def _deepeval_missing() -> bool:
    try:
        import deepeval  # noqa: F401

        return False
    except ImportError:
        return True


pytestmark = pytest.mark.skipif(_deepeval_missing(), reason="deepeval optional dependency not installed")


class ScriptedJudge:
    """按 prompt 脚本返回的假 Gateway：覆盖官方指标的典型 LLM 交互。"""

    def __init__(self, responder) -> None:
        self.responder = responder
        self.calls: list[str] = []

    def chat(self, messages, *, task=None, model=None, temperature=None, json_mode=False, **_):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        content = self.responder(prompt, json_mode)
        return ChatResult(
            content=content, model="fake-judge", provider="test",
            prompt_tokens=50, completion_tokens=30, latency_ms=1, tool_calls=[],
        )


SAMPLE = EvaluationSample(
    input="晨曦控股投资了哪家企业？",
    actual_output="晨曦控股投资了晨曦新能源。",
    expected_output="晨曦控股投资了晨曦新能源（光伏子公司）。",
    retrieval_context=["晨曦控股持有晨曦新能源的控股权，主营光伏组件。"],
    tools_called=["search_knowledge"],
    expected_tools=["search_knowledge"],
)


# ---------- 官方框架接入 ----------


def test_official_framework_import_and_provider_registered():
    import deepeval
    from deepeval.metrics import FaithfulnessMetric  # noqa: F401

    names = {p["provider"] for p in list_providers()}
    assert "native" in names and "deepeval" in names
    meta = get_provider("deepeval").get_metadata()
    assert meta["deepeval_version"] == deepeval.__version__


def test_judge_model_adapter_routes_through_gateway():
    """自定义 Judge Model：官方指标拿到的文本来自我们的 Gateway。"""
    judge_gw = ScriptedJudge(lambda prompt, jm: "ok")
    judge = GatewayJudgeModel(judge_gw, task="evaluation")
    assert judge.get_model_name() == "cognigraph-gateway:evaluation"
    out = judge.generate("你好")
    assert out == "ok" and judge_gw.calls == ["你好"]
    assert judge.calls[0]["json_mode"] is False


def test_judge_model_json_mode_for_schema():
    judge_gw = ScriptedJudge(lambda prompt, jm: '{"verdicts": []}')
    judge = GatewayJudgeModel(judge_gw)
    assert judge.generate("x", schema=object) == '{"verdicts": []}'  # schema 非 None → json_mode
    assert judge.calls[0]["json_mode"] is True


def test_judge_model_no_key_raises(monkeypatch):
    """无密钥：Judge Model 不吞 NoModelAvailable——由 provider 决定语义。"""
    from app.llm.router import NoModelAvailable

    def boom(*a, **k):
        raise NoModelAvailable("no model available")

    monkeypatch.setattr("app.api.routes.llm.get_gateway", boom)
    judge = GatewayJudgeModel(None)
    with pytest.raises(Exception, match="no model"):
        judge.generate("x")


# ---------- 无密钥：LLM 指标必须 skipped ----------


def test_llm_metric_without_key_is_skipped_not_passed():
    """无密钥环境：官方 faithfulness → skipped，绝不能计为通过。"""
    r = evaluate_with("deepeval", "faithfulness", SAMPLE)
    assert r.status == STATUS_SKIPPED
    assert r.score is None and r.passed is None
    assert r.error and "no model" in r.error.lower()
    assert r.cost is None  # 不伪造成本


def test_unsupported_metric_and_bad_threshold():
    p = get_provider("deepeval")
    assert "unsupported metric: ndcg" in p.validate_config("ndcg")[0]
    assert p.validate_config("faithfulness", {"threshold": 1.5})
    assert p.validate_config("faithfulness", {"threshold": 0.7}) == []


# ---------- 真实官方指标调用（确定性，不触网） ----------


def test_tool_correctness_real_metric_pass():
    """官方 ToolCorrectnessMetric 真实执行（无 LLM 依赖）：命中期望工具 → passed。"""
    r = evaluate_with("deepeval", "tool_correctness", SAMPLE)
    assert r.status == STATUS_PASSED, r.error
    assert r.score is not None and r.score > 0
    assert r.provider == "deepeval" and r.threshold is not None


def test_tool_correctness_real_metric_fail_on_wrong_tools():
    bad = EvaluationSample(
        input="x", actual_output="y",
        tools_called=["search_graph"], expected_tools=["search_knowledge"],
    )
    r = evaluate_with("deepeval", "tool_correctness", bad)
    assert r.status == "failed"


def test_faithfulness_real_metric_with_scripted_judge():
    """官方 faithfulness 完整管道 + 脚本 Judge（按 4.3.7 官方 schema 契约响应）。

    官方两步：retrieval_context → truths；actual_output → claims → verdicts。
    全部 claims 被支持 → score=1.0 passed（严格按官方公式）。
    """

    def responder(prompt, json_mode):
        # claims 模板的 JSON 示例键是 "claims"；truths 模板是 "truths"；
        # verdicts / reason 各按 JSON 示例键精确鉴别
        if '"claims"' in prompt:
            return '{"claims": ["晨曦控股投资了晨曦新能源"]}'
        if '"truths"' in prompt:
            return '{"truths": ["晨曦控股持有晨曦新能源的控股权"]}'
        if '"reason"' in prompt:
            return '{"reason": "回答中的全部陈述均由检索上下文支持。"}'
        return '{"verdicts": [{"verdict": "yes", "reason": "由上下文支持"}]}'

    judge = GatewayJudgeModel(ScriptedJudge(responder))
    r = evaluate_with("deepeval", "faithfulness", SAMPLE, params={"threshold": 0.5}, judge=judge)
    assert r.status == STATUS_PASSED, (r.error, r.reason)
    assert r.score is not None and r.score > 0.99  # 单条 claim 全部支持 → 1.0
    assert judge.calls  # 官方 prompt 确实走了我们的 Gateway
    # token 计量：官方对自定义模型不聚合 input_tokens → None（诚实缺失，不伪造）
    assert r.token_usage is None or r.token_usage["input"] >= 0
    assert r.reason  # 官方 reason 已带回


# ---------- native vs deepeval 同输入对照 ----------


def test_native_and_deepeval_same_input_same_output_structure():
    """对照协议：同一样本两个引擎输出同结构 MetricResult（实验 B 的基础）。"""
    r_n = evaluate_with("native", "tool_correctness", SAMPLE)
    r_d = evaluate_with("deepeval", "tool_correctness", SAMPLE)
    for r in (r_n, r_d):
        d = r.to_dict()
        assert set(d) == {
            "provider", "metric", "score", "threshold", "passed", "reason",
            "details", "latency_ms", "token_usage", "cost", "error", "status",
        }
    # 确定性指标两边语义一致：工具完全命中 → 都应通过
    assert r_n.status == STATUS_PASSED and r_d.status == STATUS_PASSED


def test_native_and_deepeval_metric_name_mapping():
    """映射表：两侧同名指标各自支持；native 还有一批 deepeval 不做的确定性指标。"""
    native_metrics = get_provider("native").supported_metrics()
    deepeval_metrics = get_provider("deepeval").supported_metrics()
    shared = set(native_metrics) & set(deepeval_metrics)
    assert {
        "faithfulness",
        "answer_relevancy",
        "contextual_relevancy",
        "contextual_recall",
        "contextual_precision",
        "g_eval",
        "tool_correctness",
    } <= shared
    # native 独有（评估核心零依赖的一部分）
    assert {"ndcg", "ranking", "exact_match", "trajectory"} <= set(native_metrics)


def test_error_status_on_framework_exception():
    """官方执行异常 → error 态（区分于 skipped），error 字段如实记录。"""

    class ExplodingGW:
        def chat(self, *a, **k):
            raise RuntimeError("judge backend exploded")

    judge = GatewayJudgeModel(ExplodingGW())
    r = evaluate_with("deepeval", "faithfulness", SAMPLE, params={"threshold": 0.5}, judge=judge)
    # 框架对 LLM 异常可能内部兜底（返回 failed）或上抛（我们转 error）——两态都不允许是 passed/skipped
    assert r.status in (STATUS_ERROR, "failed")
    assert r.status != STATUS_PASSED
