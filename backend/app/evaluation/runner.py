"""ExperimentRunner：数据集 × 被测对象 × 评估器 → 批量执行 → 聚合指标。

并行：max_workers>1 且目标非 agent 时用线程池（每 case 独立 Session 与 Target）；
agent 目标有状态（DB 写入、HITL 暂停）强制串行。Celery 引入后大负载改走 Worker。
聚合：pass_rate / mean_score / per_evaluator / per_tag / attribution_counts / latency p50 p95。
"""

from __future__ import annotations

import hashlib
import json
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
    if not config.evaluators:
        raise ValueError("config.evaluators is empty")
    # V0.9.1：指标适用范围前置校验——检索目标不能配 faithfulness 等问答指标
    # （修复"chunk_id 列表被 str() 当答案喂给 LLM 指标"的输入类型错误）
    from app.evaluation.targets import validate_metric_target

    matrix_errors: list[str] = []
    for spec in config.evaluators:
        matrix_errors.extend(validate_metric_target(config.target_type, spec.type))
    if matrix_errors:
        raise ValueError(f"metric/target mismatch: {matrix_errors}")
    provider_exec = None
    if config.provider != "native":
        # 官方框架（deepeval）等非自研引擎：走统一 Provider 协议，实验 B 的对照路径
        from app.evaluation.providers import evaluate_with, get_provider

        provider = get_provider(config.provider)
        for spec in config.evaluators:
            errors = provider.validate_config(spec.type, spec.params)
            if errors:
                raise ValueError(f"provider {config.provider} config error: {errors}")
        provider_exec = (evaluate_with, config.provider)
    else:
        for spec in config.evaluators:
            if create_evaluator(spec.type, spec.params) is None:
                raise ValueError(f"unknown native evaluator: {spec.type}")
    if config.max_workers > 1 and config.target_type != "agent" and len(dataset.cases) > 1:
        case_results = _run_parallel(db, dataset, config, provider_exec)
    else:
        target = create_target(config.target_type, db, config.target_config)
        case_results = [_run_case(db, target, config, case, provider_exec) for case in dataset.cases]

    return _aggregate(exp_id, dataset, config, case_results)


def _score_case(config: ExperimentConfig, case, out, provider_exec) -> list[Score]:
    """按 provider 语义给单 case 打分。provider_exec=None 走自研评估器。"""
    if provider_exec is None:
        scores: list[Score] = []
        from app.evaluation.evaluators import create_evaluator

        for spec in config.evaluators:
            ev = create_evaluator(spec.type, spec.params)
            try:
                scores.append(ev.score(case, out.output, trace=out.trace))  # type: ignore[arg-type]
            except Exception as e:  # noqa: BLE001 — 评估器抛错记为 0 分，不中断实验
                scores.append(Score(spec.type, 0.0, {"error": str(e)}, passed=None))
        return scores
    evaluate_with, provider_name = provider_exec
    from app.evaluation.providers import EvaluationSample

    sample = EvaluationSample(
        input=str(case.input),
        actual_output=None if out.output is None else str(out.output),
        expected_output=None if case.expected is None else str(case.expected),
        context=[],
        retrieval_context=[
            str(h.get("content") or "") for h in (out.trace or {}).get("hits") or [] if h.get("content")
        ],
        tools_called=_tools_called(out.trace),
        expected_tools=list(case.expected_tools or []) if hasattr(case, "expected_tools") else [],
        trace=out.trace or {},
        metadata={"case_id": case.id, "tags": list(case.tags or [])},
    )
    scores = []
    for spec in config.evaluators:
        r = evaluate_with(provider_name, spec.type, sample, spec.params)
        # 四态 → Score：skipped/error 不冒充通过（passed=None），detail 如实记录
        passed = True if r.status == "passed" else (False if r.status == "failed" else None)
        detail = dict(r.details or {})
        detail["status"] = r.status
        if r.reason:
            detail["reason"] = r.reason
        if r.token_usage:
            detail["token_usage"] = r.token_usage
        if r.error:
            detail["error"] = r.error[:300]
        scores.append(
            Score(
                spec.type,
                float(r.score) if r.score is not None else 0.0,
                detail,
                passed=passed,
            )
        )
    return scores


def _tools_called(trace: dict[str, Any]) -> list[str]:
    return [
        str((e.get("data") or {}).get("tool"))
        for e in (trace or {}).get("events") or []
        if e.get("type") == "tool_called"
    ]


def _case_status(scores: list, target_error: str | None) -> tuple[str, bool]:
    """从指标状态推导 Case 四态（V0.9.1 修复：skipped/error 不再冒充通过）。

    规则（优先级从高到低）：
    - target_error → error（被测对象都没跑成）
    - 任一指标 passed=False → failed
    - 任一指标 error（score.detail.error 且无 passed 判定）→ error
    - 无任何有效判定（全 skipped）→ skipped
    - 有有效判定且全通过，但存在 skipped → partial（通过但覆盖不全）
    - 其余 → passed
    """
    if target_error:
        return "error", False
    has_failed = any(s.passed is False for s in scores)
    if has_failed:
        return "failed", False
    # 指标 error 态：detail.status=error（provider 路径）或 detail 含 error 键（原生路径）
    has_error = any(
        s.passed is None and (
            s.detail.get("status") == "error" or ("status" not in s.detail and "error" in s.detail)
        )
        for s in scores
    )
    if has_error:
        return "error", False
    has_valid = any(s.passed is not None for s in scores)
    if not has_valid:
        return "skipped", False
    has_skipped = any(s.passed is None for s in scores)
    if has_skipped:
        return "partial", False
    return "passed", True


def _run_case(db: Session, target, config: ExperimentConfig, case, provider_exec=None) -> CaseResult:
    """单个 case：repeat 重试至通过或用尽，取最后一次结果。"""
    last: CaseResult | None = None
    for _ in range(max(1, config.repeat)):
        try:
            out = target.run(case.input)
        except Exception as e:  # noqa: BLE001 — 目标抛异常（如模型未配置）记为该 case 的错误
            from app.evaluation.targets import TargetOutput

            out = TargetOutput(output=None, trace={}, latency_ms=0, error=f"{type(e).__name__}: {e}")
        scores = _score_case(config, case, out, provider_exec)
        status, passed = _case_status(scores, out.error)
        last = CaseResult(
            case_id=case.id,
            output=out.output,
            scores=scores,
            passed=passed,
            status=status,
            attribution=(
                attribute(config.target_type, case, out.output, out.trace, passed, out.error)
                if status in ("passed", "failed") or out.error else None
            ),
            latency_ms=out.latency_ms,
            trace=out.trace,
            error=out.error,
        )
        if passed:
            break  # repeat 只为重试不稳定的目标，通过即停
    return last  # type: ignore[return-value]


def _run_parallel(db: Session, dataset: Dataset, config: ExperimentConfig, provider_exec) -> list[CaseResult]:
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
            futures[pool.submit(_run_case, case_db, target, config, case, provider_exec)] = case.id
            order.append(case.id)
        results_by_id = {cid: fut.result() for fut, cid in futures.items()}
    for s in sessions:
        s.close()
    return [results_by_id[cid] for cid in order]


def _aggregate(exp_id: str, dataset: Dataset, config: ExperimentConfig, results: list[CaseResult]) -> ExperimentResult:
    n = len(results)
    status_counts = {"passed": 0, "failed": 0, "skipped": 0, "error": 0, "partial": 0}
    for r in results:
        status_counts[r.status] = status_counts.get(r.status, 0) + 1
    passed_n = status_counts["passed"]
    valid = [r for r in results if r.status in ("passed", "failed")]
    all_scores = [s for r in results if not r.error for s in r.scores if s.passed is not None]
    per_evaluator: dict[str, list[float]] = {}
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
        protocol="v3",
        comparison_key=hashlib.sha256(json.dumps({
            "cases": [c.to_dict() for c in dataset.cases],
            "valid": sorted(r.case_id for r in valid),
            "provider": config.provider,
            "metrics": [e.to_dict() for e in config.evaluators],
        }, sort_keys=True).encode()).hexdigest(),
        # 保留旧客户端字段，排名使用有效通过率。
        pass_rate=(passed_n + status_counts["partial"]) / n if n else 0.0,
        mean_score=sum(r.weighted_score for r in valid) / len(valid) if valid else 0.0,
        per_evaluator=per_evaluator,
        per_tag=per_tag,
        attribution_counts=attribution_counts,
        latency_p50_ms=_percentile(latencies, 0.5),
        latency_p95_ms=_percentile(latencies, 0.95),
        case_results=results,
        n_failed=status_counts["failed"],
        n_skipped=status_counts["skipped"],
        n_error=status_counts["error"],
        n_partial=status_counts["partial"],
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
                "dataset_id": r.dataset_id,
                **r.rates,
                "experiment_id": r.experiment_id,
                "pass_rate": round(r.pass_rate, 4),
                "mean_score": round(r.mean_score, 4),
                "p95_ms": r.latency_p95_ms,
                "top_attribution": max(r.attribution_counts.items(), key=lambda kv: kv[1])[0]
                if r.attribution_counts
                else "none",
            }
        )
    eligible = [row for row in rows if row.get("valid_pass_rate") is not None]
    groups = {
        (r.protocol, r.dataset_id, r.comparison_key)
        for r in results if r.protocol == "v3" and r.valid_pass_rate is not None
    }
    best = None
    if len(groups) == 1 and len(eligible) >= 2:
        best = max(eligible, key=lambda row: (row["valid_pass_rate"], row["mean_score"]))
    for row in rows:
        comparable = best is not None and row.get("valid_pass_rate") is not None
        row["pass_rate_gap"] = round(row["valid_pass_rate"] - best["valid_pass_rate"], 4) if comparable else None
        row["mean_score_gap"] = round(row["mean_score"] - best["mean_score"], 4) if comparable else None
    keys = sorted({k for r in results for k in r.per_evaluator})
    per_evaluator = {
        k: {label: round(r.per_evaluator[k], 4) if k in r.per_evaluator else None
            for label, r in zip(labels, results, strict=True)}
        for k in keys
    }
    return {
        "rows": rows,
        "best": best["label"] if best else None,
        "per_evaluator": per_evaluator,
        "n_experiments": len(results),
        "compared_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
