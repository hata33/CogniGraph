"""统一评估 Provider 层：native（自研）+ deepeval（官方对照）。用法：

    from app.evaluation.providers import evaluate_with, EvaluationSample

    sample = EvaluationSample(input=..., actual_output=..., retrieval_context=[...])
    r_native = evaluate_with("native", "faithfulness", sample)
    r_deepeval = evaluate_with("deepeval", "faithfulness", sample)  # 同输入同结构
"""

from app.evaluation.providers.base import (
    STATUS_ERROR,
    STATUS_FAILED,
    STATUS_PASSED,
    STATUS_SKIPPED,
    EvaluationSample,
    MetricResult,
)
from app.evaluation.providers.registry import (
    deepeval_available,
    evaluate_with,
    get_provider,
    list_providers,
    supported_metrics,
)

__all__ = [
    "STATUS_PASSED",
    "STATUS_FAILED",
    "STATUS_SKIPPED",
    "STATUS_ERROR",
    "EvaluationSample",
    "MetricResult",
    "deepeval_available",
    "evaluate_with",
    "get_provider",
    "list_providers",
    "supported_metrics",
]
