"""模型路由：给定任务与可选的指定模型，返回按顺序尝试的候选列表（含降级链）。"""

from collections.abc import Sequence

from app.llm.registry import ModelSpec, Registry


class NoModelAvailable(RuntimeError):
    pass


def _fallback_pool(registry: Registry, exclude: set[str]) -> list[ModelSpec]:
    # 降级池：未指定任务偏好时按优先级；排除已尝试的
    return sorted(
        (m for m in registry.models.values() if m.available and m.name not in exclude),
        key=lambda m: (m.priority, m.name),
    )


def plan(registry: Registry, task: str, requested: str | None = None) -> list[ModelSpec]:
    """返回候选模型，从最优先到最后兜底。空列表表示无可用模型。"""
    if requested:
        primary = registry.get(requested)
        chain = [primary] if primary.available else []
        return chain + _fallback_pool(registry, {primary.name})

    tag = registry.tag_for(task)
    chain = sorted(
        (m for m in registry.models.values() if m.available and tag in m.tags),
        key=lambda m: (m.priority, m.name),
    )
    # 带任务标签的模型全部失败后，退到任意可用模型
    return chain + _fallback_pool(registry, {m.name for m in chain})


def describe(chain: Sequence[ModelSpec]) -> list[str]:
    return [m.name for m in chain]
