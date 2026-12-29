"""统一评估 Provider 协议（V0.8 M3.3）。

评估核心（evaluators.py）保持零依赖；Provider 层在它之上做"同一数据、不同引擎"
的对照执行：native（自研）与 deepeval（官方框架）实现同一协议，输出同一
MetricResult 结构。这样实验 B（自研 vs DeepEval 对照）只是换 provider 名。

设计要点：
- 输入 EvaluationSample 是纯数据（不依赖 native 的 Case，也不依赖 deepeval 的
  LLMTestCase）——两个方向的转换各自在自己的 adapter 里；
- 输出四态 status：passed / failed / skipped / error。
  * passed：score 达标
  * failed：score 未达标
  * skipped：评估器不可用（无模型密钥）/ 前置条件不满足（如无检索上下文）——
    **不计失败，也不冒充通过**
  * error：评估器执行异常（解析失败、框架错误）——计失败但不给分数
- token_usage / cost 只在真实计量可得时回填，否则 None（不伪造）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

STATUS_PASSED = "passed"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_ERROR = "error"


@dataclass
class EvaluationSample:
    """统一评估输入。各 Provider 从中取自己需要的字段。"""

    input: str
    actual_output: str | None = None
    expected_output: str | None = None
    context: list[str] = field(default_factory=list)  # 参考上下文（如有）
    retrieval_context: list[str] = field(default_factory=list)  # 检索到的文本块（保序）
    tools_called: list[str] = field(default_factory=list)
    expected_tools: list[str] = field(default_factory=list)
    trace: dict[str, Any] = field(default_factory=dict)  # 原始执行轨迹（归因用）
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class MetricResult:
    """统一评估输出。与 provider 无关，实验对比/落库都用这个结构。"""

    provider: str
    metric: str
    score: float | None
    threshold: float | None
    passed: bool | None
    reason: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    latency_ms: int = 0
    token_usage: dict[str, int] | None = None  # 真实计量可得时回填
    cost: float | None = None  # 不可得时 None，不伪造
    error: str | None = None
    status: str = STATUS_PASSED

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "metric": self.metric,
            "score": self.score,
            "threshold": self.threshold,
            "passed": self.passed,
            "reason": self.reason,
            "details": self.details,
            "latency_ms": self.latency_ms,
            "token_usage": self.token_usage,
            "cost": self.cost,
            "error": self.error,
            "status": self.status,
        }


class EvaluationProvider(Protocol):
    """统一评估接口：同一份样本，按指标名评分。"""

    name: str

    def evaluate(self, metric: str, sample: EvaluationSample, params: dict[str, Any] | None = None) -> MetricResult: ...

    def supported_metrics(self) -> list[str]: ...

    def validate_config(self, metric: str, params: dict[str, Any] | None = None) -> list[str]:
        """返回配置错误列表（空 = 合法）。默认实现检查指标名是否支持。"""
        if metric not in self.supported_metrics():
            return [f"unsupported metric: {metric}"]
        return []

    def get_metadata(self) -> dict[str, Any]: ...
