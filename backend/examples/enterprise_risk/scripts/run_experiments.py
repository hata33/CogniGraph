"""实验 A / B / C 运行器（V0.8 M4）。

实验 A：Native RAG（bm25/vector/hybrid±rerank）vs LightRAG（naive/local/global/hybrid/mix）
         —— 同一数据集纯检索对照。可比维度：内容命中率（证据片段能否召回）、
         检索来源、延迟；不可比：分数量纲（协议明确标注）。
实验 B：native 评估器 vs deepeval 官方指标 —— 相同数据、相同答案、相同检索上下文
         的评分对照（平均分、通过率、相关系数、LLM 指标在无密钥时记 skipped）。
实验 C：Ontology + LightRAG + Agent 协同场景（业务问答闭环，需模型密钥与已建图谱）。
实验 D：DeepEval 评估 LightRAG 问答质量 —— RagQATarget(retriever=lightrag) 检索→生成，
        官方 faithfulness/answer_relevancy/contextual_recall 评分，与 native 检索后端同题对照。

无模型密钥时的诚实语义：
- 检索实验（A）完全可跑（HashingEmbedder + BM25 纯本地）；
- LLM 评估与 LightRAG 图谱构建记录为 skipped/unavailable，不填虚构数值；
- 结果 JSON 写入 docs/experiments/results/（git 可追踪），并在 stdout 打印摘要。

用法：
    cd backend
    uv run python -m examples.enterprise_risk.scripts.run_experiments --exp a
    uv run python -m examples.enterprise_risk.scripts.run_experiments --exp b
    uv run python -m examples.enterprise_risk.scripts.run_experiments --exp a --skip-graph
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

REPO_ROOT = ROOT.parent  # 仓库根（docs/ 在这里）
HERE = Path(__file__).resolve().parents[1]
DATASET = HERE / "datasets" / "eval_questions.jsonl"
RESULTS_DIR = REPO_ROOT / "docs" / "experiments" / "results"

NATIVE_PLANS = [
    {"label": "A1-native-bm25", "target": "unified", "config": {"provider": "native", "mode": "bm25", "rerank": False}},
    {"label": "A2-native-vector", "target": "unified", "config": {"provider": "native", "mode": "vector", "rerank": False}},
    {"label": "A3-native-hybrid", "target": "unified", "config": {"provider": "native", "mode": "hybrid", "rerank": False}},
    {"label": "A4-native-hybrid-rerank", "target": "unified", "config": {"provider": "native", "mode": "hybrid", "rerank": True}},
]
LIGHTRAG_PLANS = [
    {"label": "A5-lightrag-naive", "target": "unified", "config": {"provider": "lightrag", "mode": "naive"}},
    {"label": "A6-lightrag-local", "target": "unified", "config": {"provider": "lightrag", "mode": "local"}},
    {"label": "A7-lightrag-global", "target": "unified", "config": {"provider": "lightrag", "mode": "global"}},
    {"label": "A8-lightrag-hybrid", "target": "unified", "config": {"provider": "lightrag", "mode": "hybrid"}},
    {"label": "A9-lightrag-mix", "target": "unified", "config": {"provider": "lightrag", "mode": "mix"}},
]

# V0.9.1 证据级评估（修复：此前用 expected_answer 做 contains，错误企业的相同数值也会命中）
# - document_recall：期望文档（稳定 slug）是否在检索来源
# - evidence_recall：重点题核对结构化事实，其余题核对原文片段
EVIDENCE_METRICS = [
    {"type": "document_recall", "params": {}},
    {"type": "evidence_recall", "params": {"min_ratio": 0.5}},
]
EVIDENCE_METRICS_LIGHT = [
    {"type": "evidence_recall", "params": {"min_ratio": 0.5}},
]


def _load_dataset_rows() -> list[dict]:
    return [json.loads(ln) for ln in DATASET.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _make_case_rows(rows: list[dict]) -> list[dict]:
    """JSONL → evaluation Case 行（保留 category 作为 tag，供 per_tag 聚合）。

    V0.9.1：无答案题（refusal_expected）剔出检索实验——拒答能力需要问答级
    实验单独评估，留在检索集里只会系统性拉低 pass_rate 且无信息量。
    """
    out = []
    facts = json.loads(DATASET.with_name("evidence_facts.json").read_text(encoding="utf-8"))
    for r in rows:
        if r["metadata"].get("refusal_expected"):
            continue
        out.append(
            {
                "id": r["case_id"],
                "input": r["question"],
                "expected": r["expected_answer"],
                "tags": [r["category"], r["difficulty"]],
                "metadata": {
                    "expected_evidence": r["expected_evidence"],
                    "evidence_facts": facts.get(r["case_id"], []),
                    "expected_document_ids": r["expected_document_ids"],
                    "review_status": r["metadata"].get("review_status"),
                },
            }
        )
    return out


def _check_llm_available() -> bool:
    try:
        from app.llm.router import resolve_model

        resolve_model("agent")
        return True
    except Exception:  # noqa: BLE001
        return False


def _graph_ready(db, index_name: str) -> bool:
    from app.rag.graph_index import GraphIndex

    row = db.query(GraphIndex).filter_by(name=index_name).first()
    return bool(row and row.status == "ready")


def run_a(args) -> int:
    """实验 A：检索对照（V0.9.1 证据级评估协议）。

    评估协议 v2（本次修复）：
    - document_recall（native 专属）：期望文档 slug 在检索来源中 → 1.0
    - evidence_recall：结构化事实全部命中，或原文片段命中 ≥50%
    无答案题（refusal_expected）剔除——拒答需问答级实验单独评估。
    旧协议（contains @ expected_answer）结果保留在 results/experiment_a_v1_baseline.json。
    """
    from app.core.db import SessionLocal
    from app.evaluation.runner import run_experiment
    from app.rag.vector import default_embedder
    from app.evaluation.schemas import Case, Dataset, EvaluatorSpec, ExperimentConfig

    rows = _load_dataset_rows()
    details = []
    case_rows = _make_case_rows(rows)
    cases = [Case(**c) for c in case_rows]
    dataset = Dataset(id="exp-a-retrieval", name=f"enterprise-risk-{len(cases)}", cases=cases)

    plans = [*NATIVE_PLANS]
    if args.graph_index:
        plans += LIGHTRAG_PLANS

    db = SessionLocal()
    results: dict[str, dict] = {}
    try:
        llm_ok = _check_llm_available()
        graph_ok = _graph_ready(db, args.graph_index or "risk-graph")
        for plan in plans:
            target_cfg = dict(plan["config"])
            if target_cfg.get("provider") == "lightrag":
                target_cfg["index_name"] = args.graph_index or "risk-graph"
                if not llm_ok:
                    results[plan["label"]] = {"status": "skipped", "reason": "no LLM key: keyword extraction unavailable"}
                    continue
                if not graph_ok:
                    results[plan["label"]] = {"status": "unavailable", "reason": f"graph index not ready: {args.graph_index}"}
                    continue
            if target_cfg.get("provider") == "native":
                target_cfg["index_name"] = args.native_index or "default"
            metrics = EVIDENCE_METRICS if target_cfg.get("provider") == "native" else EVIDENCE_METRICS_LIGHT
            cfg = ExperimentConfig(
                target_type=plan["target"],
                target_config=target_cfg,
                evaluators=[EvaluatorSpec(type=m["type"], params=m["params"]) for m in metrics],
                provider="native",
            )
            t0 = time.perf_counter()
            try:
                res = run_experiment(db, dataset, cfg, experiment_id=f"a-{plan['label']}-{uuid.uuid4().hex[:6]}")
                for case in res.case_results:
                    details.append({
                        "plan": plan["label"], "case_id": case.case_id, "status": case.status,
                        "sources": [h.get("source") for h in case.trace.get("hits", [])],
                        "scores": [score.to_dict() for score in case.scores],
                        "error": case.error,
                    })
                results[plan["label"]] = {
                    "status": "ok" if not res.n_error else "error",
                    **res.rates,
                    "per_evaluator": res.per_evaluator,
                    "p50_ms": res.latency_p50_ms,
                    "p95_ms": res.latency_p95_ms,
                    "per_tag": res.per_tag,
                    "wall_s": round(time.perf_counter() - t0, 1),
                    "n": res.n_cases,
                }
            except Exception as e:  # noqa: BLE001 — 实验失败如实记录
                results[plan["label"]] = {"status": "error", "reason": f"{type(e).__name__}: {e}"}
    finally:
        db.close()

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    detail_file = RESULTS_DIR / "experiment_a_v3_cases.jsonl"
    with detail_file.open("w", encoding="utf-8", newline="\n") as stream:
        for item in details:
            print(json.dumps(item, ensure_ascii=False), file=stream)
    payload = {
        "experiment": "A: native vs lightrag retrieval (eval protocol v3)",
        "dataset": dataset.name,
        "embedder": default_embedder().name,
        "native_index": args.native_index,
        "graph_index": args.graph_index,
        "excluded_refusals": [r["case_id"] for r in rows if r["metadata"].get("refusal_expected")],
        "structured_cases": sum(bool(c.metadata.get("evidence_facts")) for c in cases),
        "results": results,
    }
    _emit("experiment_a_v3", payload, results)
    render_report(RESULTS_DIR / "experiment_a_v3.json")
    return int(any(row["status"] == "error" for row in results.values()))


def render_report(path: Path) -> None:
    """只读取已保存的实验结果，保证表格与 JSON 使用同一批统计量。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    lines = [
        "# 实验 A · 检索协议 v3", "",
        f"嵌入模型 {data['embedder']}。题集 {data['dataset']}，其中 {data['structured_cases']} 题使用结构化事实。"
        f"另有 {len(data['excluded_refusals'])} 道拒答题留给问答评估。",
        "",
        "| 方案 | 状态 | 有效通过率 | 覆盖率 | 文档召回均值 | 证据召回均值 | P50 / P95 (ms) |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    def pct(value):
        return "—" if value is None else f"{value:.2%}"

    for name, row in data["results"].items():
        metrics = row.get("per_evaluator", {})
        timing = f"{row['p50_ms']} / {row['p95_ms']}" if "p50_ms" in row else "—"
        lines.append(
            f"| {name} | {row['status']} | {pct(row.get('valid_pass_rate'))} | "
            f"{pct(row.get('eval_coverage'))} | {pct(metrics.get('document_recall'))} | "
            f"{pct(metrics.get('evidence_recall'))} | {timing} |"
        )
    lines.extend([
        "", "股权和担保重点题按来源校验每条标注事实，其余题按标注摘录匹配，不能识别所有同义改写。",
        "Native 同时要求命中期望文档，LightRAG 仅评估证据。跨引擎不按整体通过率排名。",
        "跳过和错误原因见[汇总](results/experiment_a_v3.json)，逐题来源与评分见[明细](results/experiment_a_v3_cases.jsonl)。",
    ])
    (path.parent.parent / "01-retrieval-v3.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_b(args) -> int:
    """实验 B：native vs deepeval 评分对照。同一批 (input, expected, context)。"""
    from app.evaluation.providers import EvaluationSample, evaluate_with

    rows = _load_dataset_rows()
    # 固定上下文：用真实检索构造（native hybrid，top5）保证与实验 A 同源
    sample_ctx = _build_contexts(rows, args)

    metrics = ["faithfulness", "answer_relevancy", "contextual_recall", "tool_correctness"]
    paired: list[dict] = []
    llm_ok = _check_llm_available()
    for row in rows:
        if not row["expected_answer"]:
            continue  # 无答案题不进 faithfulness 对照（无标准答案可比）
        ctx = sample_ctx.get(row["case_id"], [])
        sample = EvaluationSample(
            input=row["question"],
            actual_output=row["expected_answer"],  # 对照评分用标准答案作为被评输出（隔离检索质量变量）
            expected_output=row["expected_answer"],
            retrieval_context=ctx,
            tools_called=["search_knowledge"],
            expected_tools=["search_knowledge"],
            metadata={"case_id": row["case_id"]},
        )
        for metric in metrics:
            rn = evaluate_with("native", metric, sample)
            rd = evaluate_with("deepeval", metric, sample)
            paired.append(
                {
                    "case_id": row["case_id"],
                    "metric": metric,
                    "native": {"score": rn.score, "status": rn.status},
                    "deepeval": {"score": rd.score, "status": rd.status},
                }
            )

    # 聚合：成对有效样本（两侧都出分）的相关系数与一致率
    from statistics import correlation, mean

    summary: dict[str, dict] = {}
    for metric in metrics:
        pairs = [p for p in paired if p["metric"] == metric]
        both = [p for p in pairs if p["native"]["score"] is not None and p["deepeval"]["score"] is not None]
        native_scores = [p["native"]["score"] for p in both]
        deepeval_scores = [p["deepeval"]["score"] for p in both]
        agree = sum(1 for p in both if abs(p["native"]["score"] - p["deepeval"]["score"]) < 0.25) / len(both) if both else None
        entry = {
            "n_paired": len(both),
            "n_native_skipped": sum(1 for p in pairs if p["native"]["status"] == "skipped"),
            "n_deepeval_skipped": sum(1 for p in pairs if p["deepeval"]["status"] == "skipped"),
            "native_mean": round(mean(native_scores), 4) if native_scores else None,
            "deepeval_mean": round(mean(deepeval_scores), 4) if deepeval_scores else None,
            "agreement_025": round(agree, 4) if agree is not None else None,
        }
        if len(both) >= 3:
            try:
                entry["pearson_r"] = round(correlation(native_scores, deepeval_scores), 4)
            except ValueError:  # 常数序列
                entry["pearson_r"] = None
        summary[metric] = entry

    payload = {
        "experiment": "B: native vs deepeval scoring",
        "design_note": (
            "同一 (input, actual_output, expected_output, retrieval_context) 分别过 native "
            "与 deepeval 官方指标。actual_output 取标准答案以隔离检索质量变量（只测裁判口径差异）。"
            "同名指标计算方法不同（native answer_relevancy 走 statement-verdict，官方走反向问题生成），"
            "分数差异预期存在，相关性只统计两侧都出分的成对样本。"
        ),
        "llm_available": llm_ok,
        "summary": summary,
        "detail_rows": paired if args.detail else None,
        "skipped_note": None if llm_ok else "LLM 指标在无密钥环境记录 skipped，不填虚拟分数。",
    }
    return _emit("experiment_b", payload, {k: v for k, v in summary.items()})



def run_d(args) -> int:
    """实验 D：DeepEval 评估 LightRAG 问答质量（V0.9.2）。

    管线：RagQATarget(retriever=lightrag) → aquery_data 取 context → Gateway 生成
    → DeepEval 官方指标（faithfulness / answer_relevancy / contextual_recall）评分。
    与 native 检索后端（retriever=native）同题对照——同一生成模型、同一指标、
    只切检索后端，归因清晰。

    无密钥时如实 skipped：LightRAG 查询、生成、Judge 三者任一不可用都记录原因。
    """
    from app.core.db import SessionLocal
    from app.evaluation.providers import deepeval_available
    from app.evaluation.schemas import Case, Dataset, EvaluatorSpec, ExperimentConfig
    from app.evaluation.service import run_and_save

    llm_ok = _check_llm_available()
    _db = SessionLocal()
    try:
        graph_ok = _graph_ready(_db, args.graph_index) if args.graph_index else False
    finally:
        _db.close()
    de_ok = deepeval_available()
    ready = llm_ok and graph_ok and de_ok

    metrics = [
        {"type": "faithfulness", "params": {}},
        {"type": "answer_relevancy", "params": {}},
        {"type": "contextual_recall", "params": {}},
    ]
    plans = [
        {"label": "D1-native-rag-qa",
         "config": {"retriever": "native", "mode": "hybrid", "top_k": 5, "index_name": args.native_index}},
        {"label": "D2-lightrag-local",
         "config": {"retriever": "lightrag", "mode": "local", "top_k": 5, "index_name": args.graph_index}},
        {"label": "D3-lightrag-hybrid",
         "config": {"retriever": "lightrag", "mode": "hybrid", "top_k": 5, "index_name": args.graph_index}},
    ]

    rows = _make_case_rows(_load_dataset_rows())
    cases = [
        Case(id=r["id"], input=r["input"], expected=r["expected"], tags=r["tags"], metadata=r["metadata"])
        for r in rows
    ]
    dataset = Dataset(id="enterprise-risk-54-qa", name="enterprise-risk-54-qa", cases=cases)

    if not ready:
        reasons = []
        if not llm_ok:
            reasons.append("生成/裁判模型不可用（无密钥）")
        if not graph_ok:
            reasons.append(f"图谱索引 {args.graph_index!r} 未就绪（lightrag 查询需要已建索引）")
        if not de_ok:
            reasons.append("deepeval 未安装（uv sync --extra deepeval）")
        payload = {
            "experiment": "D: deepeval evaluates lightrag rag-qa",
            "protocol": "v1",
            "status": "skipped",
            "skipped_reasons": reasons,
            "plans": [p["label"] for p in plans],
            "metrics": [m["type"] for m in metrics],
            "skipped_note": "密钥与索引就绪后重跑：python -m examples.enterprise_risk.scripts.run_experiments --exp d",
        }
        return _emit("experiment_d", payload, {"status": "skipped", "reasons": reasons})

    db = SessionLocal()
    try:
        results = {}
        for plan in plans:
            cfg = ExperimentConfig(
                target_type="rag_qa",
                target_config=plan["config"],
                evaluators=[EvaluatorSpec(**m) for m in metrics],
                provider="deepeval",
                max_workers=1,
            )
            saved = run_and_save(db, dataset, cfg, label=plan["label"])
            results[plan["label"]] = {
                "valid_pass_rate": saved["valid_pass_rate"],
                "eval_coverage": saved["eval_coverage"],
                "status_counts": saved["status_counts"],
                "per_evaluator": saved["per_evaluator"],
                "p95_ms": saved["latency_p95_ms"],
            }
        payload = {
            "experiment": "D: deepeval evaluates lightrag rag-qa",
            "protocol": "v1",
            "design_note": (
                "同一数据集、同一生成模型、同一 DeepEval 指标，只切换检索后端"
                "（native hybrid vs lightrag local/hybrid）——答案质量差异归因于检索层。"
                "faithfulness 测答案对检索内容的忠实度，answer_relevancy 测切题度，"
                "contextual_recall 测检索内容对标准答案的覆盖度。"
            ),
            "results": results,
        }
        return _emit("experiment_d", payload, results)
    finally:
        db.close()


def run_c(args) -> int:
    """实验 C：Ontology + LightRAG + Agent 协同（需密钥 + 已建图谱）。"""
    llm_ok = _check_llm_available()
    if not llm_ok:
        payload = {
            "experiment": "C: ontology + lightrag + agent collaboration",
            "status": "skipped",
            "reason": "no LLM key: agent runtime cannot run",
            "scene": SCENE,
            "checklist": CHECKLIST,
        }
        return _emit("experiment_c", payload, {"status": "skipped"})
    # 有密钥路径留给真实模型环境；这里只落骨架与提示
    payload = {
        "experiment": "C: ontology + lightrag + agent collaboration",
        "status": "manual-required",
        "reason": "实验 C 需真实模型密钥与已构建图谱索引，本环境不自动执行",
        "scene": SCENE,
        "checklist": CHECKLIST,
        "how_to_run": (
            "1) DEEPSEEK_API_KEY 或 DASHSCOPE_API_KEY 配置后启动后端；"
            "2) 导入文档并构建 risk-graph 索引；"
            "3) 在 Agent Debugger 用 SCENE 提问并走 HITL 审批；"
            "4) 用 Evaluation Lab 对该 run 做轨迹评估（tool_correctness / trajectory）。"
        ),
    }
    return _emit("experiment_c", payload, {"status": "manual-required"})


SCENE = (
    "某集团有哪些存在债务风险的投资企业？这些企业之间是否存在关联担保关系？"
    "请给出风险等级、预警原因、计算依据和制度引用。"
)
CHECKLIST = [
    "1. Ontology 解析业务概念及规则（Enterprise/负债率/担保 概念 + 第五条/第十二条/第十五条规则）",
    "2. LightRAG 检索企业关系和关联担保（search_graph，多跳链）",
    "3. Native RAG 获取财务数据及制度原文（search_knowledge）",
    "4. Calculator 进行数值计算（负债率验证、担保占比）",
    "5. Rule Engine 执行确定性风险判断（apply_rules）",
    "6. Agent Runtime 组织执行过程（HITL：对外报送动作需审批）",
    "7. Context Engine 管理上下文预算（检索证据注入 + Token 截断）",
    "8. Agent Debugger 展示完整轨迹（检索/规则/审批事件）",
    "9. Evaluation System 验证执行过程和最终结果（trajectory + tool_correctness）",
    "异常场景：财务数据缺失 / 制度版本冲突 / 证据冲突 / 工具选择错误 / 图谱索引不可用 / 预算耗尽 / 审批拒绝",
]


def _build_contexts(rows: list[dict], args) -> dict[str, list[str]]:
    """用 native hybrid 检索为每条问题构造 context（实验 B 的固定上下文源）。"""
    from app.rag.unified import LightRAGRetriever, RetrievalRequest  # noqa: F401 — 保持导入路径稳定

    from app.core.db import SessionLocal
    from app.rag.unified import NativeRetriever

    ctx: dict[str, list[str]] = {}
    db = SessionLocal()
    try:
        retriever = NativeRetriever(db)
        for row in rows:
            req = RetrievalRequest(
                query=row["question"],
                provider="native",
                mode="hybrid",
                top_k=5,
                index_name=args.native_index or "default",
                only_context=True,
                rerank=False,
            )
            r = retriever.retrieve(req)
            ctx[row["case_id"]] = [h.content for h in r.hits]
    finally:
        db.close()
    return ctx


def _emit(name: str, payload: dict, results: dict) -> int:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"{name}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n== {payload['experiment']} ==")
    for k, v in results.items():
        print(f"  {k}: {json.dumps(v, ensure_ascii=False)[:160]}")
    print(f"\nresults written to {out}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="实验 A/B/C/D 运行器")
    parser.add_argument("--exp", choices=["a", "b", "c", "d"], required=True)
    parser.add_argument("--native-index", default="default")
    parser.add_argument("--graph-index", default="risk-graph", help="空字符串跳过 lightrag 方案")
    parser.add_argument("--detail", action="store_true", help="实验 B 输出逐 case 明细")
    parser.add_argument("--skip-graph", action="store_true", help="实验 A 只跑 native 四方案")
    args = parser.parse_args()
    if args.skip_graph:
        args.graph_index = ""
    if args.exp == "a":
        return run_a(args)
    if args.exp == "b":
        return run_b(args)
    if args.exp == "d":
        return run_d(args)
    return run_c(args)


if __name__ == "__main__":
    raise SystemExit(main())
