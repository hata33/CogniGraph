"""rag_metrics 新评估器测试：LLM 用 mock gateway，确定性指标直接断言。"""

from __future__ import annotations

import json

from app.evaluation.evaluators import create_evaluator
from app.evaluation.schemas import Case


class MockResult:
    model = "mock"

    def __init__(self, data: dict):
        self._text = json.dumps(data, ensure_ascii=False)

    @property
    def text(self) -> str:
        return self._text


class MockGateway:
    """按 prompt 关键字返回对应 JSON。"""

    def chat(self, messages, **_):
        p = messages[0]["content"]
        if "truths" in p:
            return MockResult({"truths": ["公司成立于2020年", "主营是AI"]})
        if "claims" in p and "事实性" in p:
            return MockResult({"claims": ["公司成立于2020年", "主营是区块链"]})
        if "verdicts" in p and "支持" in p:
            return MockResult({"verdicts": [{"verdict": "yes"}, {"verdict": "no"}]})
        if "steps" in p:
            return MockResult({"steps": ["检查事实", "检查完整性"]})
        if "score" in p:
            return MockResult({"score": 0.8, "reason": "基本正确"})
        return MockResult({"verdicts": [True, False]})


TRACE = {"hits": [{"content": "公司成立于2020年，主营AI。"}, {"content": "2021年上市。"}]}
CASE = Case("c1", "公司什么时候成立的？", "2020年成立")


def test_faithfulness():
    s = (
        create_evaluator("faithfulness").score(CASE, "公司2020年成立，做区块链。", trace=TRACE, gateway=MockGateway())
        if False
        else None
    )
    ev = create_evaluator("faithfulness")
    ev.gateway = MockGateway()
    s = ev.score(CASE, "公司2020年成立，做区块链。", trace=TRACE)
    assert s.value == 0.5 and s.passed is False
    assert s.detail["n_truths"] == 2


def test_answer_relevancy():
    ev = create_evaluator("answer_relevancy")
    ev.gateway = MockGateway()
    s = ev.score(CASE, "成立于2020年。主营AI。", trace=TRACE)
    assert 0 <= s.value <= 1


def test_contextual_recall():
    ev = create_evaluator("contextual_recall")
    ev.gateway = MockGateway()
    s = ev.score(CASE, "", trace=TRACE)
    assert s.passed is not None


def test_contextual_precision():
    ev = create_evaluator("contextual_precision")
    ev.gateway = MockGateway()
    s = ev.score(CASE, "", trace=TRACE)
    assert 0 <= s.value <= 1


def test_g_eval():
    ev = create_evaluator("g_eval", {"criteria": "正确性"})
    ev.gateway = MockGateway()
    s = ev.score(CASE, "2020年成立")
    assert s.value == 0.8 and s.passed is True
    assert len(s.detail["steps"]) == 2


def test_tool_correctness_modes():
    trace = {"events": [{"type": "tool_called", "data": {"tool": t}} for t in ["search", "kb_query"]]}
    c = Case("a", "x", "y")
    set_ev = create_evaluator("tool_correctness", {"expected_tools": ["kb_query", "search"]})
    assert set_ev.score(c, "", trace=trace).passed is True
    exact_ev = create_evaluator("tool_correctness", {"expected_tools": ["kb_query", "search"], "match_mode": "exact"})
    s = exact_ev.score(c, "", trace=trace)
    assert s.value == 0.0 and s.passed is False
    order_ev = create_evaluator("tool_correctness", {"expected_tools": ["search", "kb_query"], "match_mode": "order"})
    assert order_ev.score(c, "", trace=trace).value == 1.0


def test_no_context_skips():
    for t in ("faithfulness", "contextual_precision", "contextual_recall"):
        ev = create_evaluator(t)
        ev.gateway = MockGateway()
        s = ev.score(CASE, "x", trace={})
        assert s.detail.get("skipped") and s.passed is None


def test_ask_reads_chatresult_content():
    """回归：真实 ChatResult 的字段是 content 而非 text——此前 _ask 读错字段导致全部 skipped。"""
    from app.evaluation.rag_metrics import FaithfulnessEvaluator

    class RealChatResult:
        model = "real"
        content = json.dumps({"truths": ["t1"]})
        prompt_tokens = 1
        completion_tokens = 1

    class RealGateway:
        def chat(self, messages, **_):
            return RealChatResult()

    ev = FaithfulnessEvaluator(gateway=RealGateway())
    s = ev.score(CASE, "任意回答", trace=TRACE)
    assert s.detail.get("skipped") is None
