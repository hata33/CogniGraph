from app.evaluation import runner, service
from app.evaluation.schemas import EvaluatorSpec, ExperimentConfig, Score
from tests.test_eval_correctness import _run_with_scores


def test_statuses_and_roundtrip(db, monkeypatch):
    good = Score("a", 1, {}, passed=True)
    skip = Score("b", 0, {"skipped": "no key"}, passed=None)
    cases = [
        [good],
        [Score("a", 0, {}, passed=False)],
        [skip],
        [Score("a", 0, {"status": "error"}, passed=None)],
        [good, skip],
    ]
    result = _run_with_scores(lambda c, _: cases[int(c.id[1:])], n=5)
    assert result.eval_coverage == 0.4 and result.valid_pass_rate == 0.5
    counts = result.to_dict()["status_counts"]
    assert len(counts) == 5 and set(counts.values()) == {1}
    assert "b" not in result.per_evaluator
    ds = service.create_dataset(db, name="roundtrip", cases=[{"id": "q", "input": "q", "expected": "a"}])
    cfg = ExperimentConfig("rag", {}, [EvaluatorSpec("contains")])
    result.dataset_id = ds["id"]
    monkeypatch.setattr(service, "run_experiment", lambda *args: result)
    ids = []
    for i in range(2):
        result.experiment_id = f"exp-{i}"
        ids.append(service.run_and_save(db, result.dataset_id, cfg)["experiment_id"])
    for row in [
        service.list_experiments(db)[0],
        service.get_experiment(db, ids[0])["result"],
        service.compare(db, ids)["rows"][0],
    ]:
        assert row["valid_pass_rate"] == 0.5 and row["eval_coverage"] == 0.4
        assert row["status_counts"] == counts


def test_no_ranking_without_comparable_samples():
    good = _run_with_scores(lambda *_: [Score("a", 1, {}, passed=True)], n=1)
    skip = _run_with_scores(lambda *_: [Score("b", 0, {}, passed=None)], n=1)
    comp = runner.compare_experiments([good, skip], ["a", "b"])
    assert comp["best"] is None and comp["per_evaluator"]["a"]["b"] is None
    skip.dataset_id = "other"
    assert runner.compare_experiments([good, skip])["best"] is None


def test_explicit_skip_takes_precedence_over_diagnostic_error():
    score = Score("faithfulness", 0, {"status": "skipped", "error": "no model available"}, passed=None)
    result = _run_with_scores(lambda *_: [score], n=1)
    assert result.n_skipped == 1 and result.n_error == 0


def test_incompatible_data_and_historical_results_do_not_rank():
    one = _run_with_scores(lambda *_: [Score("a", 1, {}, passed=True)], n=1)
    two = _run_with_scores(lambda *_: [Score("a", 1, {}, passed=True)], n=1)
    two.dataset_id = "other"
    assert runner.compare_experiments([one, two])["best"] is None
    two.dataset_id = one.dataset_id
    two.protocol = "legacy"
    assert runner.compare_experiments([one, two])["best"] is None
