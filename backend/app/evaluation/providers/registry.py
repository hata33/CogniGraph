"""评估 Provider 注册表（V0.8 M3.3）。

- native：始终可用（零依赖核心）
- deepeval：可选依赖（uv sync --extra deepeval），未安装时不在注册表——
  基础服务零感知，评估接口返回可用 provider 列表如实反映
- ragas：预留位，本次不集成（配置校验会明确拒绝并提示）
"""

from __future__ import annotations

from typing import Any

from app.evaluation.providers.base import EvaluationProvider, EvaluationSample, MetricResult
from app.evaluation.providers.native import NativeProvider

_PROVIDERS: dict[str, type] = {"native": NativeProvider}


def deepeval_available() -> bool:
    try:
        import deepeval  # noqa: F401

        return True
    except ImportError:
        return False


if deepeval_available():
    from app.evaluation.providers.deepeval_adapter import DeepEvalProvider

    _PROVIDERS["deepeval"] = DeepEvalProvider


def list_providers() -> list[dict[str, Any]]:
    return [get_provider(name).get_metadata() for name in sorted(_PROVIDERS)]


def get_provider(name: str, **kwargs) -> EvaluationProvider:
    cls = _PROVIDERS.get(name)
    if cls is None:
        raise LookupError(
            f"unknown evaluation provider: {name}. available: {sorted(_PROVIDERS)}"
            + ("" if name != "ragas" else "（ragas 为预留扩展位，本次未集成）")
        )
    return cls(**kwargs)


def supported_metrics(provider: str) -> list[str]:
    return get_provider(provider).supported_metrics()


def evaluate_with(
    provider: str,
    metric: str,
    sample: EvaluationSample,
    params: dict[str, Any] | None = None,
    **provider_kwargs,
) -> MetricResult:
    """统一入口：实验 B 的对照执行从这一行走（native/deepeval 同输入同输出结构）。"""
    p = get_provider(provider, **provider_kwargs)
    return p.evaluate(metric, sample, params)
