"""DeepEval 官方框架 Adapter（V0.8 M3.3 / M3.5）。

真正调用官方 Metric 与 TestCase（不是指标名模拟）：
- TestCase 转换：EvaluationSample → deepeval.LLMTestCase（retrieval_context、
  expected_output、tools_called/expected_tools 转 ToolCall）；
- 指标映射：官方 FaithfulnessMetric / AnswerRelevancyMetric /
  ContextualRelevancyMetric / ContextualRecallMetric / ContextualPrecisionMetric /
  GEval / ToolCorrectnessMetric，全部以选定版本 4.3.7 实际类与签名构造；
- 结果转换：metric.score / reason / success / threshold / input_tokens /
  output_tokens / error → MetricResult；
- 四态语义：NoModelAvailable（无密钥）→ skipped（不冒充通过）；DeepEvalError 与
  其他异常 → error；skipped 指标（官方 is_successful=None）→ skipped；
- token_usage 从 metric.input_tokens / output_tokens 真实回填；cost 仅在
  evaluation_cost > 0 时回填（我们未配置价格表时不伪造，保持 None）。

注意：同名指标在 native 与 deepeval 中计算方法不同（例：native 的
answer_relevancy 走 statement-verdict 变体，官方走反向问题生成 + embedding 相似度），
分数不要求一致——映射表与差异记录在 docs/modules/07-deepeval-integration.md。
"""

from __future__ import annotations

import time
from typing import Any

from app.evaluation.providers.base import (
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_SKIPPED,
    EvaluationSample,
    MetricResult,
)
from app.evaluation.providers.deepeval_model import GatewayJudgeModel
from app.llm.router import NoModelAvailable


class DeepEvalProvider:
    name = "deepeval"

    def __init__(self, judge: GatewayJudgeModel | None = None) -> None:
        self.judge = judge

    # ---- 指标映射（官方类，4.3.7 实际签名） ----

    def _build_metric(self, metric: str, threshold: float, params: dict[str, Any] | None):
        from deepeval.metrics import (
            AnswerRelevancyMetric,
            ContextualPrecisionMetric,
            ContextualRecallMetric,
            ContextualRelevancyMetric,
            FaithfulnessMetric,
            GEval,
            ToolCorrectnessMetric,
        )
        from deepeval.test_case import SingleTurnParams

        params = params or {}
        judge = self.judge or GatewayJudgeModel()
        if metric == "faithfulness":
            return FaithfulnessMetric(threshold=threshold, model=judge, include_reason=True, strict_mode=False)
        if metric == "answer_relevancy":
            return AnswerRelevancyMetric(threshold=threshold, model=judge, include_reason=True, strict_mode=False)
        if metric == "contextual_relevancy":
            return ContextualRelevancyMetric(threshold=threshold, model=judge, include_reason=True, strict_mode=False)
        if metric == "contextual_recall":
            return ContextualRecallMetric(threshold=threshold, model=judge, include_reason=True, strict_mode=False)
        if metric == "contextual_precision":
            return ContextualPrecisionMetric(threshold=threshold, model=judge, include_reason=True, strict_mode=False)
        if metric == "tool_correctness":
            # 4.3.7：即使工具名确定性比对，metric 构造也解析默认模型（参数比较用）——
            # 必须显式传 judge，避免回退 OpenAI 密钥探测
            return ToolCorrectnessMetric(threshold=threshold, model=judge, strict_mode=False)
        if metric == "g_eval":
            criteria = params.get("criteria") or "回答相对于标准答案的正确性与完整性"
            return GEval(
                name="CogniGraph G-Eval",
                evaluation_params=[
                    SingleTurnParams.INPUT,
                    SingleTurnParams.ACTUAL_OUTPUT,
                    SingleTurnParams.EXPECTED_OUTPUT,
                ],
                criteria=criteria,
                evaluation_steps=params.get("evaluation_steps"),
                model=judge,
                threshold=threshold,
                strict_mode=False,
            )
        raise LookupError(
            f"deepeval provider does not support metric: {metric}. "
            f"supported: {self.supported_metrics()}"
        )

    def evaluate(self, metric: str, sample: EvaluationSample, params: dict[str, Any] | None = None) -> MetricResult:
        t0 = time.perf_counter()
        params = params or {}
        threshold = float(params.get("threshold", 0.5))
        try:
            from deepeval.errors import DeepEvalError
            from deepeval.test_case import LLMTestCase, ToolCall

            tc = self._to_test_case(sample, ToolCall, LLMTestCase)
            m = self._build_metric(metric, threshold, params)
            try:
                m.measure(tc)
            except NoModelAvailable as e:
                # 无模型密钥：基础设施不可用 → skipped，不冒充通过
                return self._result(
                    metric, threshold, score=None, passed=None, reason=None, details={},
                    latency_ms=self._ms(t0), error=f"no model available: {e}", status=STATUS_SKIPPED,
                )
            except DeepEvalError as e:
                return self._result(
                    metric, threshold, score=None, passed=None, reason=None, details={},
                    latency_ms=self._ms(t0), error=f"deepeval error: {e}", status=STATUS_ERROR,
                )

            # 官方 skipped 语义（前置条件不满足，如无 retrieval_context）
            if getattr(m, "skipped", False):
                return self._result(
                    metric, threshold, score=None, passed=None,
                    reason=getattr(m, "reason", None) or "skipped by deepeval",
                    details={"error": getattr(m, "error", None)},
                    latency_ms=self._ms(t0), error=str(getattr(m, "error", "")) or None,
                    status=STATUS_SKIPPED,
                )

            score = getattr(m, "score", None)
            success = getattr(m, "success", None)
            error = getattr(m, "error", None)
            if score is None:
                return self._result(
                    metric, threshold, score=None, passed=None, reason=None,
                    details={"error": error}, latency_ms=self._ms(t0),
                    error=str(error or "metric produced no score"), status=STATUS_ERROR,
                )
            status = STATUS_PASSED if success else STATUS_FAILED
            return self._result(
                metric, threshold, score=float(score), passed=bool(success),
                reason=getattr(m, "reason", None),
                details={"verbose_logs": self._slim(getattr(m, "verbose_logs", None))},
                latency_ms=self._ms(t0), token_usage=self._tokens(m), cost=self._cost(m),
                error=str(error) if error else None, status=status,
            )
        except LookupError:
            raise
        except NoModelAvailable as e:
            return self._result(
                metric, threshold, score=None, passed=None, reason=None, details={},
                latency_ms=self._ms(t0), error=f"no model available: {e}", status=STATUS_SKIPPED,
            )
        except ImportError as e:
            return self._result(
                metric, threshold, score=None, passed=None, details={},
                latency_ms=self._ms(t0), error=f"deepeval not installed: {e}", status=STATUS_ERROR,
            )
        except Exception as e:  # noqa: BLE001 — 框架级异常如实报告
            return self._result(
                metric, threshold, score=None, passed=None, details={},
                latency_ms=self._ms(t0), error=f"{type(e).__name__}: {e}", status=STATUS_ERROR,
            )

    def supported_metrics(self) -> list[str]:
        return [
            "faithfulness",
            "answer_relevancy",
            "contextual_relevancy",
            "contextual_recall",
            "contextual_precision",
            "g_eval",
            "tool_correctness",
        ]

    def validate_config(self, metric: str, params: dict[str, Any] | None = None) -> list[str]:
        if metric not in self.supported_metrics():
            return [f"unsupported metric: {metric}"]
        params = params or {}
        th = params.get("threshold", 0.5)
        try:
            if not 0.0 <= float(th) <= 1.0:
                return ["threshold must be within [0, 1]"]
        except (TypeError, ValueError):
            return ["threshold must be numeric"]
        return []

    def get_metadata(self) -> dict[str, Any]:
        import deepeval

        return {
            "provider": self.name,
            "description": "官方 DeepEval 指标（4.3.x），Judge 走 CogniGraph LLM Gateway",
            "engine": "deepeval",
            "deepeval_version": getattr(deepeval, "__version__", "unknown"),
            "judge_model": (self.judge.get_model_name() if self.judge else "cognigraph-gateway"),
        }

    # ---- 转换 ----

    @staticmethod
    def _to_test_case(sample: EvaluationSample, ToolCall, LLMTestCase) -> Any:
        kwargs: dict[str, Any] = {
            "input": sample.input,
            "actual_output": sample.actual_output or "",
        }
        if sample.expected_output is not None:
            kwargs["expected_output"] = sample.expected_output
        if sample.context:
            kwargs["context"] = list(sample.context)
        if sample.retrieval_context:
            kwargs["retrieval_context"] = list(sample.retrieval_context)
        if sample.tools_called:
            kwargs["tools_called"] = [ToolCall(name=n) for n in sample.tools_called]
        if sample.expected_tools:
            kwargs["expected_tools"] = [ToolCall(name=n) for n in sample.expected_tools]
        return LLMTestCase(**kwargs)

    @staticmethod
    def _tokens(m: Any) -> dict[str, int] | None:
        it, ot = getattr(m, "input_tokens", None), getattr(m, "output_tokens", None)
        if it is None and ot is None:
            return None
        return {"input": int(it or 0), "output": int(ot or 0)}

    @staticmethod
    def _cost(m: Any) -> float | None:
        cost = getattr(m, "evaluation_cost", None)
        # 未配置价格表时 DeepEval 记 0——0 不等于"可计算"，保持 None 不伪造
        return float(cost) if cost and float(cost) > 0 else None

    @staticmethod
    def _slim(logs: Any) -> Any:
        """verbose_logs 可能很长，落库前截断。"""
        if logs is None:
            return None
        s = str(logs)
        return s[:2000] + ("…(truncated)" if len(s) > 2000 else "")

    @staticmethod
    def _ms(t0: float) -> int:
        return int((time.perf_counter() - t0) * 1000)

    def _result(self, metric: str, threshold: float, **kw) -> MetricResult:
        kw.setdefault("details", {})
        return MetricResult(provider=self.name, metric=metric, threshold=threshold, **kw)
