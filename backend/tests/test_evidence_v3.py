import pytest

from app.evaluation.rag_metrics import EvidenceRecallEvaluator
from app.evaluation.schemas import Case


@pytest.mark.parametrize(
    "hits,expected",
    [
        ([], False),
        (["另一家科技有限公司：持股比例 65%，主业为光伏组件制造。"], False),
        (["晨曦新能源有限公司：持股比例 55%，主业为光伏组件制造。"], False),
        (["晨曦新能源有限公司", "持股比例 65%，主业为光伏组件制造。"], False),
        (["晨曦新能源有限公司持股比例55%。另一家公司持股比例65%。"], False),
        (["chenxi-solar：持股比例 0.65"], True),
        (["晨曦新能源有限公司持股比例65%"], True),
    ],
)
def test_ownership_evidence(hits, expected):
    case = Case(
        "1",
        "持股比例",
        "65%",
        metadata={
            "expected_evidence": "晨曦新能源有限公司（chenxi-solar）：持股比例 65%，主业为光伏组件制造。",
            "evidence_facts": [
                {
                    "subject": "晨曦新能源有限公司",
                    "aliases": ["chenxi-solar"],
                    "relation": "持股比例",
                    "value": "65",
                    "unit": "%",
                }
            ],
        },
    )
    trace = {"hits": [{"content": text} for text in hits]}
    assert EvidenceRecallEvaluator().score(case, None, trace=trace).passed is expected


def test_graph_path_requires_every_directed_edge_in_the_ledger():
    from examples.enterprise_risk.scripts.run_experiments import _load_dataset_rows, _make_case_rows

    rows = _make_case_rows(_load_dataset_rows())
    case = Case(**next(row for row in rows if row["id"] == "hop-002"))
    source = "09-group-guarantee-ledger.md"
    a = {"source": source, "content": "| GR-001 | 晨曦新能源 | 晨曦精密制造 | 2,000 |"}
    b = {"source": source, "content": "| GR-002 | 晨曦精密制造 | 云岭新材料 | 3,500 |"}

    def score(*hits):
        return EvidenceRecallEvaluator().score(case, None, trace={"hits": hits})

    assert score(a, b).passed
    assert not score(a).passed
    assert not score(a, dict(b, source="unrelated.md")).passed
    assert not score(a, dict(b, content="| GR-002 | 云岭新材料 | 晨曦精密制造 | 3,500 |")).passed
