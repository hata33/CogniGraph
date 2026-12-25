"""Evaluation System：独立评估核心。设计见 docs/modules/05-evaluation.md。

模块边界：
- schemas / evaluators / runner / attribution 不依赖 Runtime / RAG 的内部类型，只认 JSON 与 Target 协议
- targets.py 是唯一接触 Runtime / RAG 的地方（适配器）
- 这使评估核心可以独立运行，未来接入其他 Agent 项目（实现 Target 协议即可）
"""

from app.evaluation.evaluators import available_evaluators, create_evaluator
from app.evaluation.runner import run_experiment
from app.evaluation.schemas import Case, Dataset, ExperimentConfig, ExperimentResult

__all__ = [
    "Case",
    "Dataset",
    "ExperimentConfig",
    "ExperimentResult",
    "available_evaluators",
    "create_evaluator",
    "run_experiment",
]
