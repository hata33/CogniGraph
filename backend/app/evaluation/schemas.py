"""评估数据模型。全部可 JSON 序列化，存 evaluation_* 表的 JSON 列。

概念：
- Dataset：一组 Case。Case 有 input、expected（标准答案）、可选 metadata（tags、difficulty）。
- Experiment：dataset × target × evaluators × config 的一次批量运行。
- CaseResult：单个 case 的输出 + 各评估器打分 + 归因。
- ExperimentResult：聚合指标。

设计原则：评估系统不依赖 Runtime / RAG 的内部类型，只认 Target 协议和 JSON。
这样它能独立运行，未来接其他 Agent 项目。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ---------- Dataset ----------


@dataclass
class Case:
    id: str
    input: Any  # 查询 / 任务 / 文本
    expected: Any  # 标准答案：字符串 / 列表 / 字典
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Case:
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class Dataset:
    id: str
    name: str
    description: str = ""
    kind: str = "rag"  # rag / agent / classification / extraction / custom
    cases: list[Case] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "kind": self.kind,
            "tags": self.tags,
            "cases": [c.to_dict() for c in self.cases],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Dataset:
        return cls(
            id=d["id"],
            name=d["name"],
            description=d.get("description", ""),
            kind=d.get("kind", "rag"),
            cases=[Case.from_dict(c) for c in d.get("cases", [])],
            tags=d.get("tags", []),
        )


# ---------- Experiment ----------


@dataclass
class EvaluatorSpec:
    """评估器配置：type + 参数。与 evaluators.py 的注册表对应。"""

    type: str
    params: dict[str, Any] = field(default_factory=dict)
    weight: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class ExperimentConfig:
    target_type: str  # rag / agent / function / lightrag / unified
    target_config: dict[str, Any]  # mode / tools / model 等
    evaluators: list[EvaluatorSpec]
    repeat: int = 1  # 重复次数（LLM 有随机性时取多次）
    max_workers: int = 1  # 并行 worker 数；agent 目标强制串行（有状态 + DB 会话）
    seed: int | None = None
    provider: str = "native"  # 评估引擎：native（自研）/ deepeval（官方对照）

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_type": self.target_type,
            "target_config": self.target_config,
            "evaluators": [e.to_dict() for e in self.evaluators],
            "repeat": self.repeat,
            "max_workers": self.max_workers,
            "seed": self.seed,
            "provider": self.provider,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> ExperimentConfig:
        return cls(
            target_type=d["target_type"],
            target_config=d.get("target_config", {}),
            evaluators=[EvaluatorSpec(**e) for e in d.get("evaluators", [])],
            repeat=d.get("repeat", 1),
            max_workers=d.get("max_workers", 1),
            seed=d.get("seed"),
            provider=d.get("provider", "native"),
        )


# ---------- Result ----------


@dataclass
class Score:
    evaluator: str
    value: float  # 0~1
    detail: dict[str, Any] = field(default_factory=dict)
    passed: bool | None = None  # None = 该评估器不判定通过与否

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class Attribution:
    """错误归因：为什么失败。attribution.py 从 trace 推断。"""

    category: str  # no_retrieval / low_rank / wrong_tool / bad_args / budget / timeout / unknown / none
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.5

    def to_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


@dataclass
class CaseResult:
    case_id: str
    output: Any
    scores: list[Score]
    passed: bool
    attribution: Attribution | None = None
    latency_ms: int = 0
    trace: dict[str, Any] = field(default_factory=dict)  # Runtime events / RetrievalTrace
    error: str | None = None
    # V0.9.1 四态：评估状态与指标状态解耦。
    # passed 语义收窄为"有效评估判定通过"（至少一个有效评估且无 failed/error/skipped-only）。
    # status ∈ passed / failed / skipped / error / partial（部分指标 skipped，其余通过）。
    status: str = "passed"  # 由 runner 从 scores 推导，见 _case_status

    @property
    def weighted_score(self) -> float:
        return sum(s.value for s in self.scores) / len(self.scores) if self.scores else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "output": self.output,
            "scores": [s.to_dict() for s in self.scores],
            "passed": self.passed,
            "status": self.status,
            "attribution": self.attribution.to_dict() if self.attribution else None,
            "latency_ms": self.latency_ms,
            "trace": self.trace,
            "error": self.error,
        }


@dataclass
class ExperimentResult:
    experiment_id: str
    dataset_id: str
    n_cases: int
    n_passed: int
    pass_rate: float
    mean_score: float
    per_evaluator: dict[str, float]  # evaluator type → mean
    per_tag: dict[str, dict[str, float]]  # tag → {pass_rate, mean_score, n}
    attribution_counts: dict[str, int]
    latency_p50_ms: int
    latency_p95_ms: int
    case_results: list[CaseResult] = field(default_factory=list)
    # ---- V0.9.1 四态聚合（与指标四态对齐）----
    protocol: str = "legacy"
    comparison_key: str = ""
    n_failed: int = 0
    n_skipped: int = 0  # 评估器没跑成的 case（无任何有效评估）
    n_error: int = 0  # 评估器执行异常的 case
    n_partial: int = 0  # 有有效评估且通过，但部分指标 skipped

    @classmethod
    def from_summary(cls, data: dict[str, Any]) -> ExperimentResult:
        """旧实验没有互斥状态，不从旧通过率反推缺失数据。"""
        fields = {k: v for k, v in data.items() if k in cls.__dataclass_fields__ and k != "case_results"}
        if data.get("protocol") == "v3":
            for state, count in data["status_counts"].items():
                fields[f"n_{state}"] = count
        return cls(**fields)

    @property
    def rates(self) -> dict[str, Any]:
        if self.protocol != "v3":
            return {"protocol": self.protocol}
        return {
            "protocol": self.protocol,
            "status_counts": {
                "passed": self.n_passed,
                "failed": self.n_failed,
                "skipped": self.n_skipped,
                "error": self.n_error,
                "partial": self.n_partial,
            },
            "eval_coverage": round(self.eval_coverage, 4),
            "valid_pass_rate": round(self.valid_pass_rate, 4) if self.valid_pass_rate is not None else None,
        }

    @property
    def skipped_rate(self) -> float:
        return self.n_skipped / self.n_cases if self.n_cases else 0.0

    @property
    def error_rate(self) -> float:
        return self.n_error / self.n_cases if self.n_cases else 0.0

    @property
    def n_valid(self) -> int:
        """有效评估 case 数（拿到了明确通过/失败判定的）。"""
        return self.n_passed + self.n_failed

    @property
    def eval_coverage(self) -> float:
        """评估覆盖率 = 有效评估 / 总样本。100% 才能解读 pass_rate。"""
        return self.n_valid / self.n_cases if self.n_cases else 0.0

    @property
    def valid_pass_rate(self) -> float | None:
        """有效通过率 = passed / (passed+failed)。

        有效评估数为 0 时为 None（不可用）——不是 0.0（0.0 会冒充"测了全挂"）。
        """
        return self.n_passed / self.n_valid if self.n_valid else None

    def to_dict(self, *, with_cases: bool = True) -> dict[str, Any]:
        d = {
            "experiment_id": self.experiment_id,
            "dataset_id": self.dataset_id,
            "n_cases": self.n_cases,
            "protocol": self.protocol,
            "comparison_key": self.comparison_key,
            "n_passed": self.n_passed,
            "pass_rate": round(self.pass_rate, 4),
            "mean_score": round(self.mean_score, 4),
            "per_evaluator": {k: round(v, 4) for k, v in self.per_evaluator.items()},
            "per_tag": {
                t: {k: round(v, 4) if isinstance(v, float) else v for k, v in m.items()}
                for t, m in self.per_tag.items()
            },
            "attribution_counts": self.attribution_counts,
            "latency_p50_ms": self.latency_p50_ms,
            "latency_p95_ms": self.latency_p95_ms,
            **self.rates,
            "skipped_rate": round(self.skipped_rate, 4),
            "error_rate": round(self.error_rate, 4),
        }
        if with_cases:
            d["case_results"] = [c.to_dict() for c in self.case_results]
        return d
