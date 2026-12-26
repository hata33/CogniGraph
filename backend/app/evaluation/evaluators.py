"""评估器。统一接口：score(case, output) -> Score。

注册表模式：EVALUATORS[type] = factory(params) -> Evaluator。新增评估器只需实现 + 注册，
Runner 与存储层不改（这也是"可独立运行"的一部分：评估器集合是可扩展的）。

实现（V0.7 骨架，全部确定性、不触网）：
- exact_match：输出与期望严格相等（可归一化）
- contains：期望是输出子串，或列表包含
- rule_based：JSON 条件树（复用 ontology.rules 的 evaluate，如 {"attr": "score", "op": ">=", "value": 0.8}）
- semantic_similarity：HashingEmbedder 余弦。baseline 性质——真语义相似度留给 LLM-judge / embedding API
- trajectory：检查 Agent 执行轨迹（期望工具序列、禁止工具、最大轮次），从 CaseResult.trace 取
- composite：多个子评估器加权
LLM-as-a-Judge 与排序指标见 ranking_judge.py（ranking / llm_judge）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.evaluation.rag_metrics import METRIC_CATALOG, create_metric_evaluator
from app.evaluation.ranking_judge import LLMJudgeEvaluator, RankingEvaluator
from app.evaluation.schemas import Case, Score
from app.rag.vector import HashingEmbedder, cosine


class Evaluator(Protocol):
    type: str

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score: ...


# ---------- helpers ----------


def _norm(v: Any) -> Any:
    """轻量归一化：字符串去空白、小写；列表排序后比较。"""
    if isinstance(v, str):
        return "".join(v.split()).lower()
    if isinstance(v, list):
        return sorted(_norm(x) for x in v)
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in v.items()}
    return v


def _expected_list(expected: Any) -> list[str]:
    """把 expected 归一成字符串列表（RAG 的相关 chunk id 列表等）。"""
    if expected is None:
        return []
    if isinstance(expected, list):
        return [str(x) for x in expected]
    return [str(expected)]


# ---------- 实现 ----------


@dataclass
class ExactMatchEvaluator:
    type: str = "exact_match"
    normalize: bool = True

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        a, b = (case.expected, output)
        if self.normalize:
            a, b = _norm(a), _norm(b)
        ok = a == b
        return Score(self.type, 1.0 if ok else 0.0, {"expected": a, "got": b}, passed=ok)


@dataclass
class ContainsEvaluator:
    """期望子串在输出里；或期望列表的每个元素都出现在输出（列表视为"必须都提到"）。"""

    type: str = "contains"
    normalize: bool = True
    all_required: bool = True  # False = 命中比例作为分数

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        out = _norm(output) if self.normalize and isinstance(output, str) else str(output)
        expected = _expected_list(case.expected)
        if not expected:
            return Score(self.type, 0.0, {"error": "no expected"}, passed=False)
        hits = [e for e in expected if (e.lower() in out.lower() if isinstance(out, str) else e in out)]
        ratio = len(hits) / len(expected)
        if self.all_required:
            return Score(
                self.type, ratio, {"hit": hits, "miss": [e for e in expected if e not in hits]}, passed=ratio == 1.0
            )
        return Score(self.type, ratio, {"hit": hits}, passed=ratio >= 0.5)


@dataclass
class RuleBasedEvaluator:
    """条件树打分。facts = {"output": output, "expected": expected, **trace 摘要}。
    条件树复用 ontology.rules.evaluate——确定性规则只有一份实现。
    """

    type: str = "rule_based"
    when: dict[str, Any] = field(default_factory=dict)
    fail_score: float = 0.0

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        from app.ontology.rules import evaluate, missing_attrs

        facts = {"output": output, "expected": case.expected, **(trace or {})}
        try:
            ok = evaluate(self.when, facts)
            return Score(
                self.type, 1.0 if ok else self.fail_score, {"missing": missing_attrs(self.when, facts)}, passed=ok
            )
        except Exception as e:  # 条件树非法 → 该 case 记 0 分并说明
            return Score(self.type, self.fail_score, {"error": str(e)}, passed=False)


@dataclass
class SemanticSimilarityEvaluator:
    """HashingEmbedder 余弦，映射到 [0,1]。baseline：对改写鲁棒、对词序不敏感。"""

    type: str = "semantic_similarity"
    threshold: float = 0.5
    dim: int = 256

    def __post_init__(self) -> None:
        self._embedder = HashingEmbedder(dim=self.dim)

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        if not isinstance(output, str) or not isinstance(case.expected, str):
            return Score(self.type, 0.0, {"error": "requires str output/expected"}, passed=False)
        sim = cosine(self._embedder.embed(case.expected), self._embedder.embed(output))
        sim = max(0.0, min(1.0, sim))
        return Score(
            self.type, sim, {"cosine": round(sim, 4), "threshold": self.threshold}, passed=sim >= self.threshold
        )


@dataclass
class TrajectoryEvaluator:
    """Agent 轨迹评估。trace 里要有 runtime 事件列表（runner 从 agent_events 或 events 收集）。

    params:
      expected_tools:   期望至少调用过这些工具（顺序不敏感）         → 全命中才 passed
      forbidden_tools:  出现即 fail
      max_iterations:   超过则 fail
      require_approval: 有 approval_requested 事件则记 detail（不判定）
    """

    type: str = "trajectory"
    expected_tools: list[str] = field(default_factory=list)
    forbidden_tools: list[str] = field(default_factory=list)
    max_iterations: int | None = None

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        trace = trace or {}
        events = trace.get("events") or []
        called: list[str] = []
        for e in events:
            if e.get("type") == "tool_called":
                called.append(e.get("data", {}).get("tool", ""))
        iterations = trace.get("iterations") or max((e.get("iteration") or 0) for e in events) if events else 0

        miss = [t for t in self.expected_tools if t not in called]
        forbidden_hit = [t for t in self.forbidden_tools if t in called]
        over = self.max_iterations is not None and iterations > self.max_iterations
        ok = not miss and not forbidden_hit and not over
        detail = {
            "called_tools": called,
            "missing_tools": miss,
            "forbidden_hit": forbidden_hit,
            "iterations": iterations,
        }
        return Score(self.type, 1.0 if ok else (0.5 if not forbidden_hit and not over else 0.0), detail, passed=ok)


@dataclass
class CompositeEvaluator:
    """加权组合多个子评估器。value = Σ(w_i * v_i) / Σw_i；passed = 全部子评估器通过。"""

    type: str = "composite"
    evaluators: list[dict[str, Any]] = field(default_factory=list)  # EvaluatorSpec dicts

    def __post_init__(self) -> None:
        self._children = [create_evaluator(e["type"], e.get("params", {})) for e in self.evaluators]
        self._weights = [e.get("weight", 1.0) for e in self.evaluators]

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        scores = [c.score(case, output, trace=trace) for c in self._children]
        total_w = sum(self._weights) or 1.0
        value = sum(s.value * w for s, w in zip(scores, self._weights, strict=True)) / total_w
        passed = all(s.passed is not False for s in scores)
        return Score(
            self.type,
            value,
            {"parts": [{k: v for k, v in s.to_dict().items()} for s in scores]},
            passed=passed,
        )


# ---------- 注册表 ----------


def create_evaluator(type_: str, params: dict[str, Any] | None = None) -> Evaluator:
    params = params or {}
    factories: dict[str, type] = {
        "exact_match": ExactMatchEvaluator,
        "contains": ContainsEvaluator,
        "rule_based": RuleBasedEvaluator,
        "semantic_similarity": SemanticSimilarityEvaluator,
        "trajectory": TrajectoryEvaluator,
        "composite": CompositeEvaluator,
        "ranking": RankingEvaluator,
        "llm_judge": LLMJudgeEvaluator,
    }
    if type_ not in factories:
        ext = create_metric_evaluator(type_, params)
        if ext is not None:
            return ext
    cls = factories.get(type_)
    if not cls:
        raise ValueError(f"unknown evaluator type: {type_}. available: {sorted(factories)}")
    return cls(**params)


def available_evaluators() -> list[dict[str, Any]]:
    return [
        {"type": "exact_match", "desc": "输出与期望严格相等（可归一化）"},
        {"type": "contains", "desc": "期望子串/列表命中输出"},
        {"type": "rule_based", "desc": "条件树判定（复用 ontology.rules）"},
        {"type": "semantic_similarity", "desc": "Hashing 余弦 baseline"},
        {"type": "trajectory", "desc": "Agent 工具轨迹检查"},
        {"type": "composite", "desc": "加权组合"},
        {"type": "ranking", "desc": "RAG 排序指标：recall / precision / mrr / hit_rate @k"},
        {"type": "llm_judge", "desc": "模型裁判 0~1 分（无模型时跳过不计失败；需人工复核校准）"},
    ] + METRIC_CATALOG
