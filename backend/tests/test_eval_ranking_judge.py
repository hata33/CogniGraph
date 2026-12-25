"""排序指标评估器与 LLM-judge。"""

import json

import pytest

from app.evaluation.evaluators import available_evaluators, create_evaluator
from app.evaluation.schemas import Case
from tests.test_agent_runtime import FakeGateway

# ---------- ranking ----------


def test_recall_at_k():
    ev = create_evaluator("ranking", {"metric": "recall", "k": 2})
    case = Case(id="c", input="q", expected=[1, 2, 3])
    assert ev.score(case, [1, 2, 9]).value == pytest.approx(2 / 3)
    # k=2 截断后只看前两位：[1,2] 命中 2/3，recall<1 → passed False
    s = ev.score(case, [1, 2, 3])
    assert s.value == pytest.approx(2 / 3) and s.passed is False
    assert ev.score(case, [9, 1, 2]).value == pytest.approx(1 / 3)  # k=2 截断为 [9,1]，只命中 1


def test_precision_mrr_hit_rate():
    case = Case(id="c", input="q", expected=[1, 2])
    prec = create_evaluator("ranking", {"metric": "precision"})
    assert prec.score(case, [1, 2, 9]).value == pytest.approx(2 / 3)
    assert prec.score(case, []).value == 0.0
    assert prec.score(case, [1, 2]).passed is None  # precision 不判通过与否

    mrr = create_evaluator("ranking", {"metric": "mrr"})
    assert mrr.score(case, [9, 1, 2]).value == pytest.approx(0.5)  # 第一个相关在 rank 2
    assert mrr.score(case, [1, 9]).value == 1.0
    assert mrr.score(case, [9, 8]).value == 0.0

    hr = create_evaluator("ranking", {"metric": "hit_rate"})
    hs = hr.score(case, [9, 1])
    assert hs.value == 1.0 and hs.passed is True
    assert hr.score(case, [9, 8]).value == 0.0 and hr.score(case, [9, 8]).passed is False


def test_ranking_edge_cases():
    ev = create_evaluator("ranking", {"metric": "recall"})
    assert ev.score(Case(id="c", input="q", expected=[1]), None).value == 0.0
    assert "no expected" in ev.score(Case(id="c", input="q", expected=None), [1]).detail["error"]
    assert (
        "unknown metric"
        in create_evaluator("ranking", {"metric": "bogus"})
        .score(Case(id="c", input="q", expected=[1]), [1])
        .detail["error"]
    )
    # expected 单值也能处理
    assert ev.score(Case(id="c", input="q", expected=1), [1, 2]).value == 1.0
    # 字符串 id 与数字 id 统一
    assert ev.score(Case(id="c", input="q", expected=["7"]), [7]).value == 1.0


# ---------- llm_judge ----------


def _judge_gateway(score=0.8, reason="基本正确", raw=None):
    body = raw if raw is not None else {"score": score, "reason": reason}
    return FakeGateway([{"content": f"```json\n{json.dumps(body, ensure_ascii=False)}\n```"}])


def test_llm_judge_scores_with_gateway():
    from app.evaluation.ranking_judge import LLMJudgeEvaluator

    ev = LLMJudgeEvaluator(criteria="是否说清了风险", gateway=_judge_gateway(0.8, "覆盖主要风险"))
    s = ev.score(Case(id="c", input="A企业有何风险", expected="负债率超标"), "负债率78%超过预警线")
    assert s.value == 0.8 and s.passed is True
    assert s.detail["reason"] == "覆盖主要风险"
    assert s.detail["judge_model"] == "fake"


def test_llm_judge_threshold():
    from app.evaluation.ranking_judge import LLMJudgeEvaluator

    ev = LLMJudgeEvaluator(gateway=_judge_gateway(0.3))
    assert ev.score(Case(id="c", input="q", expected="a"), "答案").passed is False
    ev2 = LLMJudgeEvaluator(gateway=_judge_gateway(0.5))
    assert ev2.score(Case(id="c", input="q", expected="a"), "答案").passed is True


def test_llm_judge_clamps_and_rejects_non_numeric():
    from app.evaluation.ranking_judge import LLMJudgeEvaluator

    assert LLMJudgeEvaluator(gateway=_judge_gateway(1.7)).score(Case(id="c", input="q", expected="a"), "o").value == 1.0
    s = LLMJudgeEvaluator(gateway=_judge_gateway(raw={"score": "high"})).score(
        Case(id="c", input="q", expected="a"), "o"
    )
    assert s.passed is False and "non-numeric" in s.detail["error"]


def test_llm_judge_skips_when_no_model(db):
    """无密钥：跳过（passed=None），Runner 不计失败。"""
    from app.evaluation.ranking_judge import LLMJudgeEvaluator

    ev = LLMJudgeEvaluator()  # 不注入 gateway → 走真实 get_gateway → 无密钥
    s = ev.score(Case(id="c", input="q", expected="a"), "o")
    assert s.passed is None and s.detail["skipped"] is True


def test_llm_judge_in_registry_and_catalog():
    types = {e["type"] for e in available_evaluators()}
    assert {"ranking", "llm_judge"} <= types
    assert create_evaluator("ranking", {"metric": "mrr"}) is not None


def test_ndcg_binary():
    ev = create_evaluator("ranking", {"metric": "ndcg", "k": 5})
    case = Case(id="c", input="q", expected=[1, 2])
    # 完美排序
    assert ev.score(case, [1, 2, 9, 8]).value == pytest.approx(1.0)
    # 相关的排后面 → 低于 1
    late = ev.score(case, [9, 8, 1, 2]).value
    assert 0.4 < late < 0.75
    # 无相关
    assert ev.score(case, [9, 8]).value == 0.0
    # IDCG 截断：expected 多于 ranked 长度
    one = create_evaluator("ranking", {"metric": "ndcg"}).score(Case(id="c", input="q", expected=[1, 2]), [1])
    assert one.value == pytest.approx(1.0)
