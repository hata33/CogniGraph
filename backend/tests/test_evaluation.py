"""Evaluation System：评估器、Runner 聚合、归因、对比、服务、API。"""

import pytest

from app.documents.service import ingest
from app.evaluation import service as svc
from app.evaluation.attribution import attribute
from app.evaluation.evaluators import create_evaluator
from app.evaluation.runner import compare_experiments, run_experiment
from app.evaluation.schemas import Case, CaseResult, Dataset, EvaluatorSpec, ExperimentConfig, ExperimentResult
from app.evaluation.targets import FunctionTarget, TargetError, create_target
from app.rag.indexer import Indexer
from app.rag.vector import HashingEmbedder

# ---------- 评估器 ----------


def test_exact_match():
    ev = create_evaluator("exact_match")
    case = Case(id="c", input="x", expected="资产负债率 78%")
    assert ev.score(case, "资产负债率 78%").passed is True
    assert ev.score(case, "资产负债率78%").passed is True  # 归一化去空白
    assert ev.score(case, "完全不同").passed is False
    assert ev.score(case, "完全不同").value == 0.0


def test_contains_list_ratio():
    ev = create_evaluator("contains", {"all_required": False})
    case = Case(id="c", input="x", expected=["负债率", "现金流"])
    s = ev.score(case, "负债率上升，但现金流正常")
    assert s.value == 1.0 and s.passed is True
    s2 = ev.score(case, "只提负债率")
    assert s2.value == 0.5 and s2.passed is True  # all_required=False 时 >=0.5 即通过


def test_rule_based_reuses_condition_tree():
    ev = create_evaluator(
        "rule_based",
        {
            "when": {
                "all": [
                    {"attr": "output.hits", "op": ">=", "value": 1},
                    {"attr": "output.latency_ms", "op": "<", "value": 500},
                ]
            }
        },
    )
    case = Case(id="c", input="x", expected=None)
    s = ev.score(case, {"hits": 2, "latency_ms": 120})
    assert s.passed is True
    s2 = ev.score(case, {"hits": 0, "latency_ms": 900})
    assert s2.passed is False and s2.value == 0.0
    s3 = create_evaluator("rule_based", {"when": {"attr": "nope", "op": ">=", "value": 1}}).score(case, {})
    assert s3.passed is False and s3.detail["missing"] == ["nope"]


def test_semantic_similarity_baseline():
    ev = create_evaluator("semantic_similarity", {"threshold": 0.3})
    case = Case(id="c", input="x", expected="资产负债率超过75%应预警")
    s = ev.score(case, "资产负债率超过百分之七十五的时候要发出预警")
    assert s.value > 0.2
    s2 = ev.score(case, "今天天气不错")
    assert s2.value < s.value


def test_trajectory_from_trace():
    ev = create_evaluator(
        "trajectory", {"expected_tools": ["search_knowledge"], "forbidden_tools": ["send_email"], "max_iterations": 5}
    )
    case = Case(id="c", input="t", expected=None)
    good_trace = {
        "events": [
            {"type": "tool_called", "iteration": 1, "data": {"tool": "search_knowledge"}},
            {"type": "tool_called", "iteration": 2, "data": {"tool": "calculator"}},
        ],
        "iterations": 2,
    }
    s = ev.score(case, "答案", trace=good_trace)
    assert s.passed is True and s.value == 1.0
    bad_trace = {"events": [{"type": "tool_called", "iteration": 1, "data": {"tool": "send_email"}}], "iterations": 9}
    s2 = ev.score(case, "答案", trace=bad_trace)
    assert s2.passed is False and s2.value == 0.0 and s2.detail["forbidden_hit"] == ["send_email"]
    partial = {"events": [{"type": "tool_called", "iteration": 1, "data": {"tool": "calculator"}}], "iterations": 2}
    s3 = ev.score(case, "答案", trace=partial)
    assert s3.passed is False and s3.value == 0.5  # 缺工具但没碰红线


def test_composite_weights():
    ev = create_evaluator(
        "composite",
        {
            "evaluators": [
                {"type": "contains", "params": {"all_required": False}, "weight": 3.0},
                {"type": "semantic_similarity", "params": {"threshold": 0.9}, "weight": 1.0},
            ]
        },
    )
    case = Case(id="c", input="x", expected=["负债率"])
    s = ev.score(case, "负债率上升")
    # contains=1.0(过), similarity<1(不过 threshold 0.9) → passed False
    assert s.passed is False
    assert 0.7 < s.value <= 1.0


def test_unknown_evaluator():
    with pytest.raises(ValueError, match="unknown evaluator"):
        create_evaluator("human_review")


# ---------- Targets ----------


def test_function_target_and_factory():
    t = FunctionTarget(lambda x: {"n": len(str(x))})
    o = t.run("hello")
    assert o.output == {"n": 5} and o.error is None and o.latency_ms >= 0
    with pytest.raises(TargetError, match="fn callable"):
        create_target("function", None, {"nope": 1})
    with pytest.raises(TargetError, match="unknown target"):
        create_target("mystery", None, None)


def test_agent_target_without_model(db):
    """没配密钥时 Agent 目标抛 TargetError（评估系统独立于模型可用性）。"""
    from app.evaluation.targets import create_target as ct

    t = ct("agent", db, {"task_template": "{input}"})
    with pytest.raises(TargetError, match="no model available"):
        t.run("hi")


# ---------- Runner ----------


def test_run_experiment_function_target():
    dataset = Dataset(
        id="ds",
        name="t",
        kind="classification",
        cases=[
            Case(id="c1", input="ab", expected="n2", tags=["easy"]),
            Case(id="c1b", input="abc", expected="n3", tags=["easy"]),
            Case(id="c2", input="x", expected="n1", tags=["hard"]),
        ],
    )
    cfg = ExperimentConfig(
        target_type="function",
        target_config={"fn": lambda s: f"n{len(s)}"},
        evaluators=[EvaluatorSpec(type="exact_match")],
    )
    r = run_experiment(None, dataset, cfg)
    assert r.n_cases == 3 and r.n_passed == 3 and r.pass_rate == 1.0
    assert r.per_evaluator["exact_match"] == 1.0
    assert r.per_tag["easy"]["pass_rate"] == 1.0
    assert r.attribution_counts == {"none": 3}
    assert r.latency_p95_ms >= r.latency_p50_ms


def test_run_experiment_with_failures_and_attribution():
    dataset = Dataset(
        id="ds",
        name="t",
        cases=[
            Case(id="ok", input="ab", expected="n2"),
            Case(id="boom", input="ab", expected="n2"),
        ],
    )

    def flaky(s):
        if getattr(flaky, "n", 0):
            raise RuntimeError("boom")
        flaky.n = 1
        return "n2"

    cfg = ExperimentConfig(
        target_type="function", target_config={"fn": flaky}, evaluators=[EvaluatorSpec(type="exact_match")]
    )
    r = run_experiment(None, dataset, cfg)
    assert r.pass_rate == 0.5
    failed = next(c for c in r.case_results if not c.passed)
    assert failed.attribution.category == "target_error"
    assert failed.error and "boom" in failed.error
    assert r.attribution_counts["target_error"] == 1


def test_run_experiment_requires_evaluators():
    with pytest.raises(ValueError, match="evaluators is empty"):
        run_experiment(
            None,
            Dataset(id="d", name="n", cases=[Case(id="c", input=1, expected=1)]),
            ExperimentConfig(target_type="function", target_config={"fn": lambda x: x}, evaluators=[]),
        )


# ---------- Attribution（RAG） ----------


def test_attribute_rag_categories():
    case = Case(id="c", input="q", expected=[7])
    assert attribute("rag", case, [7], {}, True).category == "none"
    a = attribute("rag", case, [], {"bm25_candidates": 0, "vector_candidates": 0, "fused": 0}, False)
    assert a.category == "no_retrieval" and a.confidence >= 0.8
    # 召回了但排在 top_k 外：hits 里有 7，输出没有
    a2 = attribute(
        "rag",
        case,
        [1, 2],
        {"bm25_candidates": 3, "fused": 3, "returned": 2, "hits": [{"chunk_id": 7}, {"chunk_id": 1}, {"chunk_id": 2}]},
        False,
    )
    assert a2.category == "low_rank"
    # 压根没召回
    a3 = attribute(
        "rag", case, [1, 2], {"bm25_candidates": 2, "fused": 2, "hits": [{"chunk_id": 1}, {"chunk_id": 2}]}, False
    )
    assert a3.category == "no_retrieval"


# ---------- compare ----------


def test_compare_experiments():
    def mk(exp_id, rate, score):
        n = 4
        p = round(rate * n)
        crs = []
        for i in range(n):
            passed = i < p
            crs.append(CaseResult(case_id=f"c{i}", output=None, scores=[], passed=passed, latency_ms=100 + i))
        return ExperimentResult(
            experiment_id=exp_id,
            dataset_id="d",
            n_cases=n,
            n_passed=p,
            n_failed=n-p,
            protocol="v3",
            pass_rate=rate,
            mean_score=score,
            per_evaluator={"contains": score},
            per_tag={},
            attribution_counts={"none": p} if p else {"low_rank": n - p},
            latency_p50_ms=100,
            latency_p95_ms=110,
            case_results=crs,
        )

    a, b = mk("e1", 0.5, 0.5), mk("e2", 0.75, 0.7)
    c = compare_experiments([a, b], labels=["baseline", "hybrid"])
    assert c["best"] == "hybrid"
    rows = {r["label"]: r for r in c["rows"]}
    assert rows["baseline"]["pass_rate_gap"] == -0.25
    assert rows["hybrid"]["pass_rate_gap"] == 0.0
    assert c["per_evaluator"]["contains"] == {"baseline": 0.5, "hybrid": 0.7}
    with pytest.raises(ValueError):
        compare_experiments([])


# ---------- service（DB） ----------


def _seed(db, gateway):
    d1 = ingest(db, gateway, "投资企业资产负债率超过75%应预警。".encode(), "制度.md")
    d2 = ingest(db, gateway, "AI Agent 上下文工程与记忆管理。".encode(), "技术.md")
    Indexer(db, embedder=HashingEmbedder(dim=64), name="default").build()
    return d1.id, d2.id


def test_dataset_crud(db, gateway):
    d = svc.create_dataset(db, name="t", kind="rag", cases=[{"id": "c1", "input": "q", "expected": [1]}])
    assert d["id"].startswith("ds_")
    assert len(svc.list_datasets(db)) == 1
    got = svc.get_dataset(db, d["id"])
    assert got["cases"][0]["expected"] == [1]
    assert "<1 cases>" in svc.get_dataset(db, d["id"], with_cases=False)["cases"]
    svc.delete_dataset(db, d["id"])
    assert svc.list_datasets(db) == []
    with pytest.raises(svc.EvaluationError) as e:
        svc.get_dataset(db, "ds_nope")
    assert e.value.status == 404
    with pytest.raises(svc.EvaluationError, match="at least one"):
        svc.create_dataset(db, name="e", cases=[])


def test_run_and_save_rag_experiment(db, gateway):
    _seed(db, gateway)
    d = svc.create_dataset(
        db,
        name="rag-set",
        kind="rag",
        cases=[
            {"id": "c1", "input": "资产负债率预警", "expected": [1], "tags": ["fin"]},
            {"id": "c2", "input": "上下文工程", "expected": [2], "tags": ["tech"]},
        ],
    )
    cfg = ExperimentConfig(
        target_type="rag",
        target_config={"mode": "hybrid", "top_k": 3},
        evaluators=[
            EvaluatorSpec(
                type="rule_based", params={"when": {"attr": "output", "op": "contains", "value": "__chunk_ids__"}}
            )
        ],
    )
    # contains 不适合列表输出；用 rule_based 检查 output（chunk_id 列表）含期望 id
    cfg.evaluators = [
        EvaluatorSpec(
            type="rule_based",
            params={
                "when": {
                    "any": [
                        {"attr": "output.0", "op": "==", "value": 1},
                    ]
                }
            },
        )
    ]
    out = svc.run_and_save(db, d["id"], cfg, label="hybrid-v1")
    exp_id = out["experiment_id"]
    summary = out["summary"]
    assert summary["n_cases"] == 2 and 0 <= summary["pass_rate"] <= 1
    assert set(summary["per_tag"]) == {"fin", "tech"}
    assert svc.list_experiments(db)[0]["experiment_id"] == exp_id
    full = svc.get_experiment(db, exp_id)
    assert len(full["result"]["case_results"]) == 2
    # 每条 case 都有归因
    assert all(c["attribution"] for c in full["result"]["case_results"])


def test_compare_endpoint_logic(db, gateway):
    _seed(db, gateway)
    d = svc.create_dataset(
        db,
        name="cmp",
        cases=[
            {"id": "c1", "input": "资产负债率", "expected": [1]},
            {"id": "c2", "input": "上下文", "expected": [2]},
        ],
    )
    for mode in ("bm25", "vector"):
        cfg = ExperimentConfig(
            target_type="rag", target_config={"mode": mode, "top_k": 2}, evaluators=[EvaluatorSpec(type="contains")]
        )
        svc.run_and_save(db, d["id"], cfg, label=mode)
    exps = svc.list_experiments(db)
    assert len(exps) == 2
    r = svc.compare(db, [e["experiment_id"] for e in exps], labels=["BM25", "Vector"])
    assert r["n_experiments"] == 2 and set(r["per_evaluator"]["contains"]) == {"BM25", "Vector"}
    with pytest.raises(svc.EvaluationError, match="at least 2"):
        svc.compare(db, [exps[0]["experiment_id"]])


def test_synthesize_dataset(db, gateway):
    _seed(db, gateway)
    d = svc.synthesize_rag_dataset(db, n=5)
    assert d["kind"] == "rag" and len(d["cases"]) == 2  # 只有 2 个 chunk
    assert all(c["expected"] and c["input"] for c in d["cases"])
    idx = Indexer(db)
    idx.load()
    # 合成集至少能被 hybrid 检索到一半以上（query 就是从文档里抽的）
    from app.rag.retriever import RetrievalConfig

    hits = idx.retriever().search(d["cases"][0]["input"], RetrievalConfig(mode="hybrid", top_k=2))
    assert hits


# ---------- API ----------


def test_eval_api_flow(client, db, gateway):
    _seed(db, gateway)
    # evaluators 目录
    evs = client.get("/api/eval/evaluators").json()["evaluators"]
    assert {e["type"] for e in evs} >= {"exact_match", "trajectory", "composite"}
    # 合成 + 运行 + 列表 + 详情 + 对比
    d = client.post("/api/eval/datasets/synthesize", json={"n": 5}).json()
    assert len(d["cases"]) == 2
    r1 = client.post(
        "/api/eval/experiments/run",
        json={
            "dataset_id": d["dataset_id"],
            "label": "bm25",
            "target_type": "rag",
            "target_config": {"mode": "bm25", "top_k": 2},
            "evaluators": [{"type": "contains"}],
        },
    )
    assert r1.status_code == 200, r1.text
    r2 = client.post(
        "/api/eval/experiments/run",
        json={
            "dataset_id": d["dataset_id"],
            "label": "hybrid",
            "target_type": "rag",
            "target_config": {"mode": "hybrid", "top_k": 2},
            "evaluators": [{"type": "contains"}],
        },
    )
    e1 = r1.json()["experiment_id"]
    e2 = r2.json()["experiment_id"]
    assert len(client.get("/api/eval/experiments").json()["experiments"]) == 2
    detail = client.get(f"/api/eval/experiments/{e1}").json()
    assert detail["result"]["n_cases"] == 2
    cmp = client.post("/api/eval/compare", json={"experiment_ids": [e1, e2], "labels": ["bm25", "hybrid"]}).json()
    assert cmp["n_experiments"] == 2 and cmp["best"] in ("bm25", "hybrid")
    assert client.post("/api/eval/compare", json={"experiment_ids": [e1]}).status_code == 422  # Pydantic min_length=2
    assert client.get("/api/eval/experiments/exp_nope").status_code == 404
    assert (
        client.post(
            "/api/eval/experiments/run",
            json={"dataset_id": "ds_nope", "target_type": "rag", "evaluators": [{"type": "contains"}]},
        ).status_code
        == 404
    )
    # 数据集删除
    assert client.delete(f"/api/eval/datasets/{d['dataset_id']}").status_code == 204
    assert (
        client.post(
            "/api/eval/experiments/run",
            json={"dataset_id": d["dataset_id"], "target_type": "rag", "evaluators": [{"type": "contains"}]},
        ).status_code
        == 404
    )


def test_eval_api_validations(client):
    assert client.post("/api/eval/datasets", json={"name": "x", "cases": []}).status_code == 422
    assert client.post("/api/eval/experiments/run", json={"dataset_id": "ds_x", "evaluators": []}).status_code == 422
    assert (
        client.post(
            "/api/eval/experiments/run",
            json={"dataset_id": "ds_x", "target_type": "mystery", "evaluators": [{"type": "exact_match"}]},
        ).status_code
        == 422
    )


def test_rag_experiment_with_ranking_evaluator(db, gateway):
    """端到端：合成数据集 × RagTarget × ranking 评估器（Recall@2 / MRR）。"""
    from app.evaluation.schemas import EvaluatorSpec as ES
    from app.rag.indexer import Indexer
    from app.rag.vector import HashingEmbedder

    d1 = gateway  # noqa: F841 — fixture 顺序保证 gateway 可用
    ingest(db, gateway, "投资企业资产负债率超过75%应预警。".encode(), "制度.md")
    ingest(db, gateway, "AI Agent 上下文工程与记忆管理。".encode(), "技术.md")
    Indexer(db, embedder=HashingEmbedder(dim=64), name="default").build()

    ds = svc.synthesize_rag_dataset(db, n=5)
    cfg = ExperimentConfig(
        target_type="rag",
        target_config={"mode": "hybrid", "top_k": 2},
        evaluators=[
            ES(type="ranking", params={"metric": "recall", "k": 2}),
            ES(type="ranking", params={"metric": "mrr"}),
        ],
    )
    out = svc.run_and_save(db, ds["dataset_id"], cfg, label="rank-test")
    s = out["summary"]
    assert s["n_cases"] == len(ds["cases"])
    assert set(s["per_evaluator"]) == {"ranking"}
    # 合成集的 query 取自文档本身，recall@2 至少命中一半
    assert s["per_evaluator"]["ranking"] >= 0.5
    detail = svc.get_experiment(db, out["experiment_id"])
    scores = detail["result"]["case_results"][0]["scores"]
    assert {sc["evaluator"] for sc in scores} == {"ranking"}
    assert any(sc["detail"].get("metric") in ("recall", "mrr") for sc in scores)


def test_parallel_same_results_as_sequential():
    """并行与串行结果一致，顺序保持。"""
    import threading

    from app.evaluation.schemas import Case, Dataset

    idents: set[int] = set()

    def fn(s):
        idents.add(threading.get_ident())
        return f"n{len(str(s))}"

    cases = [Case(id=f"c{i}", input=str(i) * (i % 3 + 1), expected=f"n{(i % 3 + 1)}", tags=["t"]) for i in range(8)]
    ds = Dataset(id="ds", name="p", cases=cases)
    seq = run_experiment(
        None,
        ds,
        ExperimentConfig(
            target_type="function", target_config={"fn": fn}, evaluators=[EvaluatorSpec(type="exact_match")]
        ),
    )
    par = run_experiment(
        None,
        ds,
        ExperimentConfig(
            target_type="function",
            target_config={"fn": fn},
            evaluators=[EvaluatorSpec(type="exact_match")],
            max_workers=4,
        ),
    )

    assert len(idents) > 1, "expected multiple threads"
    assert [c.case_id for c in par.case_results] == [c.case_id for c in seq.case_results] == [c.id for c in cases]
    assert par.pass_rate == seq.pass_rate == 1.0
    assert par.mean_score == seq.mean_score
    # repeat/max_workers 序列化往返
    cfg = ExperimentConfig(
        target_type="function", target_config={}, evaluators=[EvaluatorSpec(type="exact_match")], max_workers=4
    )
    assert ExperimentConfig.from_dict(cfg.to_dict()).max_workers == 4


def test_parallel_rag_target_with_db(db, gateway):
    """并行 RagTarget：每 case 独立 Session，DB 读一致。"""
    from app.rag.indexer import Indexer
    from app.rag.vector import HashingEmbedder

    ingest(db, gateway, "投资企业资产负债率超过75%应预警。".encode(), "制度.md")
    ingest(db, gateway, "AI Agent 上下文工程与记忆管理。".encode(), "技术.md")
    Indexer(db, embedder=HashingEmbedder(dim=64), name="default").build()

    ds = svc.synthesize_rag_dataset(db, n=5)
    for workers in (1, 3):
        cfg = ExperimentConfig(
            target_type="rag",
            target_config={"mode": "hybrid", "top_k": 2},
            evaluators=[EvaluatorSpec(type="ranking", params={"metric": "recall", "k": 2})],
            max_workers=workers,
        )
        out = svc.run_and_save(db, ds["dataset_id"], cfg, label=f"w{workers}")
        assert out["summary"]["pass_rate"] >= 0.5
    # 两次运行结果一致（并行不影响结果）
    exps = svc.list_experiments(db)
    r1 = svc.get_experiment(db, exps[-1]["experiment_id"])["result"]
    r2 = svc.get_experiment(db, exps[0]["experiment_id"])["result"]
    assert r1["pass_rate"] == r2["pass_rate"] and r1["mean_score"] == r2["mean_score"]


def test_agent_target_forced_serial(db):
    """agent 目标即使 max_workers>1 也串行（且无模型时每 case 都报 model_error）。"""
    ds = Dataset(
        id="ds", name="a", cases=[Case(id="c1", input="t1", expected="x"), Case(id="c2", input="t2", expected="x")]
    )
    cfg = ExperimentConfig(
        target_type="agent", target_config={}, evaluators=[EvaluatorSpec(type="exact_match")], max_workers=4
    )
    r = run_experiment(db, ds, cfg)
    assert r.pass_rate == 0.0
    assert all(c.attribution and c.attribution.category == "model_error" for c in r.case_results)


def test_human_review(db, gateway):
    _seed(db, gateway)
    d = svc.create_dataset(db, name="hr", cases=[{"id": "c1", "input": "资产负债率", "expected": [1]}])
    cfg = ExperimentConfig(
        target_type="rag", target_config={"mode": "hybrid", "top_k": 2}, evaluators=[EvaluatorSpec(type="contains")]
    )
    out = svc.run_and_save(db, d["dataset_id"], cfg)
    eid = out["experiment_id"]
    before = svc.get_experiment(db, eid)["result"]
    assert "human_pass_rate" not in before or before.get("human_pass_rate") is None
    r = svc.submit_human_review(db, eid, "c1", passed=True, by="专家A", note="机器判错了，实际相关")
    assert r["human_pass_rate"] == 1.0 and r["human_reviewed"] == 1
    full = svc.get_experiment(db, eid)["result"]
    case = next(c for c in full["case_results"] if c["case_id"] == "c1")
    assert case["human_passed"] is True and case["human_by"] == "专家A"
    assert full["pass_rate"] == before["pass_rate"]  # 机器口径不动
    with pytest.raises(svc.EvaluationError):
        svc.submit_human_review(db, eid, "c_nope", passed=True, by="x")
    with pytest.raises(svc.EvaluationError):
        svc.submit_human_review(db, "exp_nope", "c1", passed=True, by="x")


def test_dataset_versioning(db, gateway):
    d1 = svc.create_dataset(
        db,
        name="基础集",
        kind="rag",
        cases=[
            {"id": "c1", "input": "资产负债率", "expected": [1]},
            {"id": "c2", "input": "上下文", "expected": [2]},
        ],
    )
    cfg = ExperimentConfig(
        target_type="rag", target_config={"mode": "bm25", "top_k": 2}, evaluators=[EvaluatorSpec(type="contains")]
    )
    r1 = svc.run_and_save(db, d1["dataset_id"], cfg, label="v1")

    # 派生 v2（cases 替换）
    v2 = svc.new_dataset_version(
        db, d1["dataset_id"], case_mutations={"cases": [{"id": "n1", "input": "新查询", "expected": [1]}]}
    )
    assert v2["parent_dataset_id"] == d1["dataset_id"] and v2["version"] >= 2
    # 旧版本数据不变
    old = svc.get_dataset(db, d1["dataset_id"])
    assert len(old["cases"]) == 2
    # 旧实验仍指向旧 dataset_id，结果完好
    assert svc.get_experiment(db, r1["experiment_id"])["dataset_id"] == d1["dataset_id"]

    # 谱系
    lin = svc.dataset_lineage(db, d1["dataset_id"])
    assert lin["root"] == d1["dataset_id"]
    assert len(lin["versions"]) == 2
    assert lin["versions"][0]["experiments"] == 1

    # 孙版本
    v3 = svc.new_dataset_version(db, v2["dataset_id"])
    lin = svc.dataset_lineage(db, v3["dataset_id"])
    assert lin["root"] == d1["dataset_id"] and len(lin["versions"]) == 3

    with pytest.raises(svc.EvaluationError):
        svc.new_dataset_version(db, "ds_nope")
    with pytest.raises(svc.EvaluationError):
        svc.dataset_lineage(db, "ds_nope")
