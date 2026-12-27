"""Native Provider：自研评估器按统一协议暴露。

复用 evaluators.py 的注册表（含 rag_metrics / ranking_judge / llm_judge），
不重复实现任何指标。Score → MetricResult 的映射规则：
- detail.skipped → status=skipped（无模型/无检索上下文等前置条件不满足）
- detail.error 且无有效分数语义 → status=error
- passed=True/False → passed/failed；passed=None 且非 skipped/error → 不判定
  （Status 用 failed 语义外的 neutral？不——四态里没有 neutral，这类是
  "给出分数但不判定通过"的场景（如 ranking 的 precision），status=passed
  会误导，故用 skipped 表示"未产生通过判定"）。
"""

from __future__ import annotations

import time
from typing import Any

from app.evaluation.evaluators import create_evaluator
from app.evaluation.providers.base import (
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_SKIPPED,
    EvaluationSample,
    MetricResult,
)
from app.evaluation.schemas import Case


class NativeProvider:
    name = "native"

    # 自研指标全集（由 evaluators.create_evaluator 支持的类型）
    _METRICS = [
        "faithfulness",
        "answer_relevancy",
        "contextual_relevancy",
        "contextual_recall",
        "contextual_precision",
        "g_eval",
        "tool_correctness",
        "document_recall",
        "evidence_recall",
        "exact_match",
        "contains",
        "rule_based",
        "semantic_similarity",
        "trajectory",
        "ranking",
        "llm_judge",
        "ndcg",
    ]

    def evaluate(self, metric: str, sample: EvaluationSample, params: dict[str, Any] | None = None) -> MetricResult:
        t0 = time.perf_counter()
        case = self._to_case(sample)
        params = dict(params or {})
        # 统一输入字段 → 各评估器的输入通道对齐：
        # tool_correctness 从 trace.events 读 tools_called；直接调用 provider 时
        # sample.tools_called 就是事实来源，注入 trace 保持两引擎同一语义
        trace = dict(sample.trace or {})
        if sample.tools_called and not any(
            (e or {}).get("type") == "tool_called" for e in trace.get("events") or []
        ):
            trace["events"] = [
                {"type": "tool_called", "data": {"tool": n}} for n in sample.tools_called
            ]
        if metric == "tool_correctness" and sample.expected_tools and "expected_tools" not in params:
            params["expected_tools"] = list(sample.expected_tools)
        evaluator = create_evaluator(metric, params)
        if evaluator is None:
            return MetricResult(
                provider=self.name, metric=metric, score=None, threshold=None, passed=None,
                error=f"unknown native metric: {metric}", status=STATUS_ERROR,
                latency_ms=int((time.perf_counter() - t0) * 1000),
            )
        output = sample.actual_output
        score = evaluator.score(case, output, trace=trace)
        latency = int((time.perf_counter() - t0) * 1000)

        detail = score.detail or {}
        if detail.get("skipped"):
            status, passed = STATUS_SKIPPED, None
        elif "error" in detail and score.passed is None:
            status, passed = STATUS_ERROR, None
        elif score.passed is True:
            status, passed = STATUS_PASSED, True
        elif score.passed is False:
            status, passed = STATUS_FAILED, False
        else:
            # 给了分数但该指标不判定通过（如 ranking 的 precision / mrr）
            status, passed = STATUS_SKIPPED, None
        return MetricResult(
            provider=self.name,
            metric=metric,
            score=round(float(score.value), 4),
            threshold=self._threshold(params),
            passed=passed,
            reason=str(detail.get("reason") or detail.get("note") or "") or None,
            details=detail,
            latency_ms=latency,
            token_usage=None,  # native 评估器不聚合 token 计量（Gateway 日志侧另有）
            cost=None,
            error=str(detail.get("error")) if "error" in detail else None,
            status=status,
        )

    def supported_metrics(self) -> list[str]:
        return list(self._METRICS)

    def get_metadata(self) -> dict[str, Any]:
        return {
            "provider": self.name,
            "description": "CogniGraph 自研评估器（确定性 + LLM-QAG + LLM-judge）",
            "engine": "native",
        }

    @staticmethod
    def _threshold(params: dict[str, Any] | None) -> float | None:
        if not params:
            return None
        for k in ("threshold", "score_threshold", "min_score"):
            if k in params and params[k] is not None:
                try:
                    return float(params[k])
                except (TypeError, ValueError):
                    return None
        return None

    @staticmethod
    def _to_case(sample: EvaluationSample) -> Case:
        return Case(
            id=sample.metadata.get("case_id", "sample"),
            input=sample.input,
            expected=sample.expected_output,
            tags=list(sample.metadata.get("tags") or []),
        )
