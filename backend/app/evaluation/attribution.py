"""错误归因：从 trace 推断失败原因。目标不是完美诊断，而是把"失败"分成可操作的几类。

RAG 类别：
  no_retrieval      一路候选都没有 → 知识没入库 / 分词不匹配
  low_rank          有候选但 expected 没进 top_k → 排序问题，reranker / embedding 值得查
  filter_excluded   候选里有但被元数据过滤掉 → 过滤条件太紧
Agent 类别：
  wrong_tool        调了不该调的工具 / 没调期望工具
  bad_args          工具调了但参数错（tool_returned 是 error）
  budget            预算 / 轮次耗尽
  model_error       网关失败
通用：
  target_error      被测对象执行异常
  none              通过了，无归因
  unknown           有 trace 但对不上任何模式
"""

from __future__ import annotations

from typing import Any

from app.evaluation.schemas import Attribution, Case


def attribute_rag(case: Case, output: Any, trace: dict[str, Any], passed: bool) -> Attribution | None:
    if passed:
        return Attribution("none", "passed", {}, 1.0)
    expected = {str(x) for x in (case.expected if isinstance(case.expected, list) else [case.expected])}
    got = set(output if isinstance(output, list) else [output])
    candidates = trace.get("bm25_candidates", 0) + trace.get("vector_candidates", 0)

    if candidates == 0 and trace.get("fused", 0) == 0:
        return Attribution("no_retrieval", "no candidates from any channel", {"query": case.input}, 0.9)
    missing = expected - got
    if missing and trace.get("fused", 0) > 0:
        hits = trace.get("hits") or []
        hit_ids = {str(h["chunk_id"]) for h in hits}
        if missing <= hit_ids:
            return Attribution(
                "low_rank",
                "expected chunks retrieved but ranked below top_k",
                {"missing": sorted(missing), "returned": trace.get("returned")},
                0.7,
            )
        return Attribution(
            "no_retrieval",
            "expected chunks not retrieved at all",
            {"missing": sorted(missing), "candidates": candidates},
            0.8,
        )
    return Attribution("unknown", "retrieved extra or partial", {"expected": sorted(expected), "got": sorted(got)}, 0.4)


def attribute_agent(
    case: Case, output: Any, trace: dict[str, Any], passed: bool, error: str | None = None
) -> Attribution | None:
    if error:
        if "no model available" in error:
            return Attribution("model_error", error, {}, 1.0)
        return Attribution("target_error", error, {}, 0.9)
    if passed:
        return Attribution("none", "passed", {}, 1.0)

    events = trace.get("events") or []
    status = trace.get("status")
    if status in ("max_iterations", "budget_exceeded"):
        return Attribution("budget", f"run ended with status={status}", {"iterations": trace.get("iterations")}, 0.9)
    tool_errors = [e for e in events if e.get("type") == "tool_returned" and e.get("data", {}).get("is_error")]
    if tool_errors:
        return Attribution(
            "bad_args",
            f"{len(tool_errors)} tool call(s) errored",
            {"first": tool_errors[0].get("data", {}).get("result")},
            0.6,
        )
    if trace.get("status") == "failed":
        return Attribution("target_error", "runtime run failed", {}, 0.8)
    return Attribution("unknown", "task completed but answer wrong", {"iterations": trace.get("iterations")}, 0.3)


def attribute(
    target_type: str, case: Case, output: Any, trace: dict[str, Any], passed: bool, error: str | None = None
) -> Attribution | None:
    if target_type == "rag":
        return attribute_rag(case, output, trace, passed)
    if target_type == "agent":
        return attribute_agent(case, output, trace, passed, error)
    if error:
        return Attribution("target_error", error, {}, 0.9)
    if passed:
        return Attribution("none", "passed", {}, 1.0)
    return Attribution("unknown", "failed without trace", {}, 0.2)
