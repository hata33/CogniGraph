"""排序指标与 LLM-judge 评估器。

RankingEvaluator：RAG 检索的标准指标。output 是排序后的 chunk_id 列表（RagTarget 产出的形状），
expected 是相关 id 列表。支持 recall / precision / mrr / hit_rate 四种指标（params.metric）。

LLMJudgeEvaluator：用 Gateway 调模型给开放式输出打 0~1 分。设计约束：
- 模型不可用时返回 passed=None 的 Score（Runner 不计为失败），评测在无密钥环境依然能跑
- 分数与理由一起返回；理由进 detail 供人工复核校准（定位文档要求：模型裁判必须结合人工复核）
- gateway 可注入（测试用 FakeGateway），默认运行时从 Gateway 工厂解析
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.evaluation.schemas import Case, Score


@dataclass
class RankingEvaluator:
    """params: metric = recall | precision | mrr | hit_rate | ndcg; k = 截断位置（默认取整个输出）。"""

    type: str = "ranking"
    metric: str = "recall"
    k: int | None = None

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        got = [str(x) for x in (output if isinstance(output, list) else [output])] if output is not None else []
        expected = (
            {str(x) for x in (case.expected if isinstance(case.expected, list) else [case.expected])}
            if case.expected is not None
            else set()
        )
        if not expected:
            return Score(self.type, 0.0, {"error": "no expected ids"}, passed=False)
        k = self.k if self.k is not None else len(got)
        ranked = got[:k]

        if self.metric == "recall":
            value = len(expected & set(ranked)) / len(expected)
        elif self.metric == "precision":
            value = len(expected & set(ranked)) / len(ranked) if ranked else 0.0
        elif self.metric == "mrr":
            value = 0.0
            for rank, doc in enumerate(ranked, start=1):
                if doc in expected:
                    value = 1.0 / rank
                    break
        elif self.metric == "hit_rate":
            value = 1.0 if expected & set(ranked) else 0.0
        elif self.metric == "ndcg":
            # 二元相关性的 NDCG@k
            import math

            dcg = sum(1.0 / math.log2(i + 2) for i, d in enumerate(ranked) if d in expected)
            ideal_hits = min(len(expected), len(ranked))
            idcg = sum(1.0 / math.log2(i + 2) for i in range(ideal_hits))
            value = dcg / idcg if idcg else 0.0
        else:
            return Score(self.type, 0.0, {"error": f"unknown metric: {self.metric}"}, passed=False)

        detail = {
            "metric": self.metric,
            "k": k,
            "expected": sorted(expected),
            "got": got[:10],
            "missing": sorted(expected - set(got)),
        }
        return Score(self.type, value, detail, passed=value >= 1.0 if self.metric in ("recall", "hit_rate") else None)


@dataclass
class LLMJudgeEvaluator:
    """params: criteria（评分标准文本）、model（可选指定裁判模型）、template（可选自定义 prompt 模板）。"""

    type: str = "llm_judge"
    criteria: str = "答案是否正确、完整地回应了问题"
    model: str | None = None
    template: str = (
        "你是严格的评测裁判。根据评分标准给回答打分。\n\n"
        "问题：{input}\n标准答案：{expected}\n被评回答：{output}\n评分标准：{criteria}\n\n"
        '只输出 JSON：{{"score": 0到1的小数, "reason": "一句话理由"}}'
    )
    gateway: Any | None = None  # 测试注入；生产在 score 时解析
    _judge_pool: list = field(default_factory=list, repr=False, compare=False)

    def _resolve_gateway(self):
        if self.gateway is not None:
            return self.gateway
        from app.api.routes.llm import get_gateway

        return get_gateway()

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        try:
            gw = self._resolve_gateway()
        except Exception as e:  # noqa: BLE001 — 注册表损坏等
            return Score(self.type, 0.0, {"skipped": f"gateway unavailable: {e}"}, passed=None)
        prompt = self.template.format(input=case.input, expected=case.expected, output=output, criteria=self.criteria)
        try:
            result = gw.chat(
                [{"role": "user", "content": prompt}],
                task="reasoning",
                model=self.model,
                json_mode=True,
                temperature=0.0,
            )
            data = result.json()
        except Exception as e:  # noqa: BLE001 — 模型未配置 / 网关失败 → 跳过不计失败
            reason = str(e)
            skipped = "no model available" in reason.lower()
            return Score(self.type, 0.0, {"skipped": skipped, "error": reason[:200]}, passed=None)

        raw = data.get("score")
        try:
            value = max(0.0, min(1.0, float(raw)))
        except (TypeError, ValueError):
            return Score(
                self.type, 0.0, {"error": f"judge returned non-numeric score: {raw!r}", "raw": data}, passed=False
            )
        # 0.5 以上视为通过；人工复核用于校准这个阈值
        return Score(
            self.type,
            value,
            {
                "reason": data.get("reason"),
                "judge_model": result.model,
                "usage": {"prompt": result.prompt_tokens, "completion": result.completion_tokens},
            },
            passed=value >= 0.5,
        )
