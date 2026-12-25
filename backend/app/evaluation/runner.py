"""ExperimentRunner：数据集 × 被测对象 × 评估器 → 批量执行 → 聚合指标。

并行：max_workers>1 且目标非 agent 时用线程池（每 case 独立 Session 与 Target）；
agent 目标有状态（DB 写入、HITL 暂停）强制串行。Celery 引入后大负载改走 Worker。
聚合：pass_rate / mean_score / per_evaluator / per_tag / attribution_counts / latency p50 p95。
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.evaluation.attribution import attribute
from app.evaluation.evaluators import create_evaluator
from app.evaluation.schemas import CaseResult, Dataset, ExperimentConfig, ExperimentResult, Score
from app.evaluation.targets import create_target


def _percentile(values: list[int], p: float) -> int:
    if not values:
        return 0
    s = sorted(values)
    k = max(0, min(len(s) - 1, int(round((len(s) - 1) * p))))
    return s[k]


def run_experiment(
    db: Session, dataset: Dataset, config: ExperimentConfig, *, experiment_id: str | None = None
) -> ExperimentResult:
    exp_id = experiment_id or f"exp_{uuid.uuid4().hex[:10]}"
    evaluators = [(spec, create_evaluator(spec.type, spec.params)) for spec in config.evaluators]
    if not evaluators:
        raise ValueError("config.evaluators is empty")
    if config.max_workers > 1 and config.target_type != "agent" and len(dataset.cases) > 1:
        case_results = _run_parallel(db, dataset, config, evaluators)
    else:
        target = create_target(config.target_type, db, config.target_config)
        case_results = [_run_case(db, target, evaluators, config, case) for case in dataset.cases]

    return _aggregate(exp_id, dataset, config, case_results)


def _run_case(db: Session, target, evaluators, config: ExperimentConfig, case) -> CaseResult:
    """单个 case：repeat 重试至通过或用尽，取最后一次结果。"""
    last: CaseResult | None = None
    for _ in range(max(1, config.repeat)):
        try:
            out = target.run(case.input)
        except Exception as e:  # noqa: BLE001 — 目标抛异常（如模型未配置）记为该 case 的错误
            from app.evaluation.targets import TargetOutput

            out = TargetOutput(output=None, trace={}, latency_ms=0, error=f"{type(e).__name__}: {e}")
        scores: list[Score] = []
        for spec, ev in evaluators:
            try:
                scores.append(ev.score(case, out.output, trace=out.trace))
            except Exception as e:  # noqa: BLE001 — 评估器抛错记为 0 分，不中断实验
                scores.append(Score(spec.type, 0.0, {"error": str(e)}, passed=False))
        passed = all(s.passed is not False for s in scores) and out.error is None
        last = CaseResult(
            case_id=case.id,
            output=out.output,
            scores=scores,
            passed=passed,
            attribution=attribute(config.target_type, case, out.output, out.trace, passed, out.error),
            latency_ms=out.latency_ms,
            trace=out.trace,
            error=out.error,
        )
        if passed:
            break  # repeat 只为重试不稳定的目标，通过即停
    return last  # type: ignore[return-value]


def _run_parallel(db: Session, dataset: Dataset, config: ExperimentConfig, evaluators) -> list[CaseResult]:
    """线程池并行。SQLAlchemy Session 非线程安全：每个 case 建独立 Session 与 Target。

    结果按 dataset.cases 原始顺序返回（futures 字典保序）。
    agent 目标不走这里（有状态 + DB 写入 + HITL 暂停，串行才可靠）。
    """
    factory = sessionmaker(bind=db.get_bind(), autoflush=False, expire_on_commit=False) if db is not None else None
    workers = min(config.max_workers, len(dataset.cases))
    order: list = []
    sessions: list = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures: dict = {}
        for case in dataset.cases:
            case_db = factory() if factory else db
            if case_db is not None:
                sessions.append(case_db)
            target = create_target(config.target_type, case_db, config.target_config)
            futures[pool.submit(_run_case, case_db, target, evaluators, config, case)] = case.id
            order.append(case.id)
        results_by_id = {cid: fut.result() for fut, cid in futures.items()}
    for s in sessions:
        s.close()
    return [results_by_id[cid] for cid in order]


def _aggregate(exp_id: str, dataset: Dataset, config: ExperimentConfig, results: list[CaseResult]) -> ExperimentResult:
    n = len(results)
    passed_n = sum(1 for r in results if r.passed)
    all_scores = [s for r in results for s in r.scores]
    per_evaluator: dict[str, float] = {}
    for s in all_scores:
        per_evaluator.setdefault(s.evaluator, []).append(s.value)
    per_evaluator = {k: sum(v) / len(v) for k, v in per_evaluator.items()}

    case_by_id = {c.id: c for c in dataset.cases}
    per_tag: dict[str, dict[str, Any]] = {}
    for r in results:
        tags = case_by_id.get(r.case_id, None)
        tag_list = tags.tags if tags else []
        if not tag_list:
            tag_list = ["untagged"]
        for t in tag_list:
            m = per_tag.setdefault(t, {"pass": 0, "n": 0, "score": 0.0})
            m["n"] += 1
            m["pass"] += 1 if r.passed else 0
            m["score"] += r.weighted_score
    per_tag = {
        t: {"pass_rate": m["pass"] / m["n"], "mean_score": m["score"] / m["n"], "n": m["n"]} for t, m in per_tag.items()
    }

    attribution_counts: dict[str, int] = {}
    for r in results:
        if r.attribution:
            attribution_counts[r.attribution.category] = attribution_counts.get(r.attribution.category, 0) + 1

    latencies = [r.latency_ms for r in results]
    return ExperimentResult(
        experiment_id=exp_id,
        dataset_id=dataset.id,
        n_cases=n,
        n_passed=passed_n,
        pass_rate=passed_n / n if n else 0.0,
        mean_score=sum(r.weighted_score for r in results) / n if n else 0.0,
        per_evaluator=per_evaluator,
        per_tag=per_tag,
        attribution_counts=attribution_counts,
        latency_p50_ms=_percentile(latencies, 0.5),
        latency_p95_ms=_percentile(latencies, 0.95),
        case_results=results,
    )


def compare_experiments(results: list[ExperimentResult], labels: list[str] | None = None) -> dict[str, Any]:
    """多实验对比表。labels 与 results 一一对应（如 EXP-001 基础检索 / EXP-002 混合检索）。"""
    if not results:
        raise ValueError("no results to compare")
    labels = labels or [r.experiment_id for r in results]
    rows = []
    for label, r in zip(labels, results, strict=True):
        rows.append(
            {
                "label": label,
                "experiment_id": r.experiment_id,
                "pass_rate": round(r.pass_rate, 4),
                "mean_score": round(r.mean_score, 4),
                "p95_ms": r.latency_p95_ms,
                "top_attribution": max(r.attribution_counts.items(), key=lambda kv: kv[1])[0]
                if r.attribution_counts
                else "none",
            }
        )
    best = max(rows, key=lambda r: (r["pass_rate"], r["mean_score"]))
    # 每行 vs 最优的差值，让"哪个配置输了、差在哪"一眼可见
    for r in rows:
        r["pass_rate_gap"] = round(r["pass_rate"] - best["pass_rate"], 4)
        r["mean_score_gap"] = round(r["mean_score"] - best["mean_score"], 4)
    evaluator_keys: set[str] = set()
    for r in results:
        evaluator_keys |= set(r.per_evaluator)
    per_evaluator = {
        k: {label: round(r.per_evaluator.get(k, 0.0), 4) for label, r in zip(labels, results, strict=True)}
        for k in sorted(evaluator_keys)
    }
    return {
        "rows": rows,
        "best": best["label"],
        "per_evaluator": per_evaluator,
        "n_experiments": len(results),
        "compared_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
