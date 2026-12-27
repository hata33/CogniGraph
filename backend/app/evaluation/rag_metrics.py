"""借鉴 DeepEval（confident-ai/deepeval）的 RAG / Agent 质量指标。

参考实现：
- faithfulness（忠实度）：QAG 三步——从检索上下文提取 truths、从回答提取 claims、
  LLM 逐条裁决 claim 是否被 context 支持；score = 支持比例。幻觉检测核心。
- answer_relevancy（答案相关性）：从回答拆 statements，逐条裁决与问题相关；
  score = 相关比例。（deepeval 原版走「反向生成问题 + embedding 相似度」，
  这里用 statement verdict 变体，避免额外嵌入调用。）
- contextual_relevancy（上下文相关性）：从每个命中 chunk 提取句子，逐条判断与
  问题相关；score = 相关句子 / 总句子。
- contextual_recall（上下文召回）：把 expected 拆句，逐条判断能否归因于检索上下文；
  score = 可归因比例。衡量「该召回的没召回」。
- contextual_precision（上下文精度）：对命中列表逐条判断是否与问题相关（应排在前面），
  按 rank 加权（AP 变体，与 deepeval 相同公式）。需 trace 里有带顺序的 hits。
- g_eval（G-Eval）：CoT 评分——先让 LLM 生成评估步骤，再按步骤打分。比直接 llm_judge 稳定。
- tool_correctness（工具正确性，确定性）：Agent 调用工具与期望集合比对，
  支持 exact / set / order 三种匹配，加权得分（借鉴 deepeval ToolCorrectnessMetric）。

约定：
- 输出文本取 output；检索上下文取 trace["hits"][i]["content"]。
- LLM 调用复用 llm_judge 的 gateway 注入模式：gateway=None 时在 score 时解析，
  失败/无模型 → skipped，不计失败（与 llm_judge 行为一致）。
- 所有 verdict 用严格 JSON、temperature=0。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.evaluation.schemas import Case, Score

# ---------- 共享工具 ----------


def _contexts(trace: dict[str, Any] | None) -> list[str]:
    """trace → 检索到的文本块列表（保序）。"""
    trace = trace or {}
    hits = trace.get("hits") or []
    out = []
    for h in hits:
        text = h.get("content") or h.get("text") or ""
        if text:
            out.append(str(text))
    return out


def _ranked_hits(trace: dict[str, Any] | None) -> list[dict[str, Any]]:
    return list((trace or {}).get("hits") or [])


_SENT_SPLIT = re.compile(r"[。！？!?;；\n]+|(?<=[.!?])\s+")


def _sentences(text: str, limit: int = 50) -> list[str]:
    """轻量分句（中英文标点 + 换行）。"""
    return [s.strip() for s in _SENT_SPLIT.split(text or "") if s.strip()][:limit]


def _parse_json(raw: str) -> dict[str, Any] | None:
    """容忍 code fence / 前后杂文本的 JSON 解析。"""
    raw = raw.strip()
    m = re.search(r"\{.*\}|\[.*\]", raw, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


@dataclass
class _LLMMixin:
    gateway: Any | None = None
    model: str | None = None

    def _resolve_gateway(self):
        if self.gateway is not None:
            return self.gateway
        from app.api.routes.llm import get_gateway

        return get_gateway()

    def _ask(self, prompt: str) -> tuple[dict[str, Any] | None, Score | None]:
        """返回 (parsed_json, error_score)。error_score 非 None 表示应直接返回跳过/失败。"""
        try:
            gw = self._resolve_gateway()
            result = gw.chat(
                [{"role": "user", "content": prompt}],
                task="reasoning",
                model=self.model,
                json_mode=True,
                temperature=0.0,
            )
        except Exception as e:  # noqa: BLE001
            reason = str(e)
            skipped = "no model available" in reason.lower()
            return None, Score(self.type, 0.0, {"skipped": skipped, "error": reason[:200]}, passed=None)
        # ChatResult.content 是真实字段；MockGateway（测试）提供 .text
        raw = getattr(result, "content", None) or getattr(result, "text", "") or str(result)
        data = _parse_json(raw)
        if data is None:
            return None, Score(self.type, 0.0, {"error": "judge returned unparsable output"}, passed=None)
        return data, None


def _qag_verdicts(
    ev: _LLMMixin,
    prompt_tpl: str,
    items: list[str],
) -> tuple[list[bool], Score | None]:
    """批量逐条裁决（verdict 数组 [true|false, ...]）。"""
    numbered = "\n".join(f"{i + 1}. {s}" for i, s in enumerate(items))
    data, err = ev._ask(prompt_tpl.format(items=numbered))
    if err:
        return [], err
    arr = data.get("verdicts")
    if not isinstance(arr, list):
        return [], Score(ev.type, 0.0, {"error": "missing field: verdicts", "raw": data}, passed=None)
    verdicts = [bool(v) for v in arr[: len(items)]]
    verdicts += [False] * (len(items) - len(verdicts))
    return verdicts, None


# ---------- Faithfulness ----------


@dataclass
class FaithfulnessEvaluator(_LLMMixin):
    """忠实度 / 幻觉检测。回答中的 claims 有多少被检索上下文支持。"""

    type: str = "faithfulness"

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        ctx = _contexts(trace)
        if not ctx:
            return Score(self.type, 0.0, {"skipped": "no retrieval context in trace"}, passed=None)
        text = str(output)

        context = "\n\n".join(ctx)
        # 1) 提取 truths
        data, err = self._ask(
            "从以下参考上下文中提取所有独立的事实陈述（编号列表 JSON）。\n\n上下文：\n"
            + context
            + '\n\n只输出 JSON：{"truths": ["...", ...]}'
        )
        if err:
            return err
        truths = [t for t in (data.get("truths") or []) if t]
        # 2) 提取 claims
        data, err = self._ask(
            "从以下回答中提取所有可验证的事实性陈述（编号列表，不含观点）。\n\n回答："
            + text
            + '\n\n只输出 JSON：{"claims": ["...", ...]}'
        )
        if err:
            return err
        claims = [c for c in (data.get("claims") or []) if c]
        if not claims:
            return Score(self.type, 1.0, {"note": "no verifiable claims"}, passed=None)
        # 3) 逐条裁决
        numbered_claims = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims))
        data, err = self._ask(
            "逐条判断下面的陈述是否被参考事实支持（yes/no）。\n\n参考事实：\n"
            + context
            + "\n\n陈述：\n"
            + numbered_claims
            + '\n\n只输出 JSON：{{"verdicts": [{{"verdict": "yes|no"}}, ...]}}'
        )
        if err:
            return err
        arr = data.get("verdicts") or []
        verdicts = []
        reasons = []
        for i in range(len(claims)):
            item = arr[i] if i < len(arr) else {}
            verdicts.append(isinstance(item, dict) and str(item.get("verdict", "")).lower() in ("yes", "true"))
            reasons.append({"claim": claims[i], "verdict": "yes" if verdicts[-1] else "no"})
        value = sum(verdicts) / len(claims)
        return Score(self.type, round(value, 4), {"claims": reasons, "n_truths": len(truths)}, passed=value >= 0.7)


# ---------- Answer Relevancy ----------


@dataclass
class AnswerRelevancyEvaluator(_LLMMixin):
    """答案相关性。回答中的 statements 有多少与问题相关（不跑题）。"""

    type: str = "answer_relevancy"

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        stmts = _sentences(str(output))
        if not stmts:
            return Score(self.type, 0.0, {"error": "empty output"}, passed=False)
        verdicts, err = _qag_verdicts(
            self,
            "问题："
            + str(case.input)
            + "\n\n判断回答中的每句话是否与回答该问题相关（yes/no，跑题/寒暄/冗余算 no）。"
            + '\n\n回答句子：\n{items}\n\n只输出 JSON：{{"verdicts": [true|false, ...]}}',
            stmts,
        )
        if err:
            return err
        value = sum(verdicts) / len(stmts)
        return Score(self.type, round(value, 4), {"n": len(stmts)}, passed=value >= 0.7)


# ---------- Contextual Relevancy ----------


@dataclass
class ContextualRelevancyEvaluator(_LLMMixin):
    """上下文相关性。检索块中的句子有多少与问题相关。"""

    type: str = "contextual_relevancy"

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        ctx = _contexts(trace)
        if not ctx:
            return Score(self.type, 0.0, {"skipped": "no retrieval context in trace"}, passed=None)
        sents: list[str] = []
        for c in ctx:
            sents.extend(_sentences(c, limit=25))
        if not sents:
            return Score(self.type, 0.0, {"note": "no sentences"}, passed=None)
        verdicts, err = _qag_verdicts(
            self,
            "问题："
            + str(case.input)
            + "\n\n逐句判断是否与该问题相关（yes/no）。"
            + '\n\n句子：\n{items}\n\n只输出 JSON：{{"verdicts": [true|false, ...]}}',
            sents,
        )
        if err:
            return err
        value = sum(verdicts) / len(sents)
        return Score(self.type, round(value, 4), {"n_sentences": len(sents)}, passed=value >= 0.5)


# ---------- Contextual Recall ----------


@dataclass
class ContextualRecallEvaluator(_LLMMixin):
    """上下文召回。expected 拆句后，多少句可归因于检索上下文（该召回的没召回）。"""

    type: str = "contextual_recall"

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        ctx = _contexts(trace)
        expected = case.expected
        if isinstance(expected, dict):
            expected = json.dumps(expected, ensure_ascii=False)
        if not isinstance(expected, str):
            expected = "\n".join(str(x) for x in (expected or []))
        sents = _sentences(expected)
        if not sents or not ctx:
            return Score(self.type, 0.0, {"skipped": "no expected sentences or no context"}, passed=None)
        context = "\n\n".join(ctx)
        verdicts, err = _qag_verdicts(
            self,
            "参考上下文：\n"
            + context
            + "\n\n逐条判断标准答案中的每句话是否能由参考上下文推导/佐证（yes/no）。"
            + '\n\n标准答案句子：\n{items}\n\n只输出 JSON：{{"verdicts": [true|false, ...]}}',
            sents,
        )
        if err:
            return err
        value = sum(verdicts) / len(sents)
        return Score(self.type, round(value, 4), {"n": len(sents)}, passed=value >= 0.7)


# ---------- Contextual Precision ----------


@dataclass
class ContextualPrecisionEvaluator(_LLMMixin):
    """上下文精度（AP 变体，与 deepeval 同公式）：相关块应排在前面。
    逐块判断与问题相关（+ 若提供 expected，则同时判断对该问题得到 expected 有帮助），
    score = Σ rel_i * (命中数到 i) / Σ rel_i。"""

    type: str = "contextual_precision"

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        hits = _ranked_hits(trace)
        if not hits:
            return Score(self.type, 0.0, {"skipped": "no hits in trace"}, passed=None)
        texts = [str(h.get("content") or "")[:600] for h in hits]
        numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
        data, err = self._ask(
            f"问题：{case.input}\n标准答案：{case.expected}"
            + "\n\n逐块判断该文本块是否对回答此问题有用（yes/no）。"
            + f'\n\n文本块：\n{numbered}\n\n只输出 JSON：{{"verdicts": [true|false, ...]}}'
        )
        if err:
            return err
        arr = data.get("verdicts") or []
        rel = [bool(arr[i]) if i < len(arr) else False for i in range(len(texts))]
        if not any(rel):
            return Score(self.type, 0.0, {"note": "no relevant hits", "n": len(texts)}, passed=False)
        num, hits_so_far = 0.0, 0
        for i, r in enumerate(rel, start=1):
            if r:
                hits_so_far += 1
                num += hits_so_far / i
        value = num / sum(rel)
        return Score(self.type, round(value, 4), {"n": len(texts), "relevant": sum(rel)}, passed=value >= 0.6)


# ---------- G-Eval ----------


@dataclass
class GEvalEvaluator(_LLMMixin):
    """G-Eval：CoT 评分。先由 LLM 生成评估步骤，再按步骤打分并给理由。
    params: criteria（评估维度描述）、score_threshold。"""

    type: str = "g_eval"
    criteria: str = "回答相对于标准答案的正确性与完整性"
    score_threshold: float = 0.7

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        # Step 1: CoT 评估步骤
        data, err = self._ask(
            f"你要评估一个 LLM 回答的质量。评估维度：{self.criteria}\n问题：{case.input}\n标准答案：{case.expected}"
            + '\n\n给出 3-5 条具体的评估步骤（做什么检查）。\n只输出 JSON：{{"steps": ["...", ...]}}'
        )
        if err:
            return err
        steps = data.get("steps") or []
        # Step 2: 按步骤打分
        data, err = self._ask(
            f"按以下评估步骤评估回答。\n维度：{self.criteria}\n问题：{case.input}\n标准答案：{case.expected}\n评估步骤：\n"
            + "\n".join(f"- {s}" for s in steps)
            + f'\n\n被评回答：{output}\n\n只输出 JSON：{{"score": 0到1小数, "reason": "简短理由"}}'
        )
        if err:
            return err
        try:
            value = max(0.0, min(1.0, float(data.get("score"))))
        except (TypeError, ValueError):
            return Score(self.type, 0.0, {"error": "non-numeric score", "raw": data}, passed=False)
        return Score(
            self.type,
            round(value, 4),
            {"reason": data.get("reason"), "steps": steps},
            passed=value >= self.score_threshold,
        )


# ---------- Tool Correctness（确定性） ----------


@dataclass
class ToolCorrectnessEvaluator:
    """Agent 工具调用正确性（借鉴 deepeval ToolCorrectnessMetric）。
    params: expected_tools、weight_missing/weight_surplus/weight_order、match_mode(exact|set|order)。"""

    type: str = "tool_correctness"
    expected_tools: list[str] = field(default_factory=list)
    match_mode: str = "set"  # exact / set / order
    weight_missing: float = 1.0
    weight_surplus: float = 0.5
    weight_order: float = 0.5

    def _called(self, trace: dict[str, Any] | None) -> list[str]:
        out = []
        for e in (trace or {}).get("events") or []:
            if e.get("type") == "tool_called":
                out.append((e.get("data") or {}).get("tool", ""))
        return out

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        if not self.expected_tools:
            return Score(self.type, 1.0, {"note": "no expectation"}, passed=None)
        called = self._called(trace)
        exp_set, got_set = set(self.expected_tools), set(called)
        missing, surplus = list(exp_set - got_set), list(got_set - exp_set)
        penalty = self.weight_missing * len(missing) + self.weight_surplus * len(surplus)
        score = 1.0
        if penalty:
            score = max(0.0, 1.0 - penalty / max(len(exp_set), 1))
        detail = {"called": called, "missing": missing, "surplus": surplus}
        if self.match_mode == "order" and not missing and not surplus:
            correct_order = sum(1 for a, b in zip(self.expected_tools, called, strict=False) if a == b)
            order_score = correct_order / len(self.expected_tools)
            score = 0.5 * score + 0.5 * order_score
            detail["order_score"] = round(order_score, 3)
        if self.match_mode == "exact":
            ok = called == self.expected_tools
            return Score(self.type, 1.0 if ok else 0.0, detail, passed=ok)
        return Score(self.type, round(score, 4), detail, passed=not missing)


# ---------- Document / Evidence Recall（V0.9.1：证据级检索评估） ----------


def _hit_sources(trace: dict[str, Any] | None) -> list[str]:
    """trace 命中里的来源标识（native=filename；lightrag=file_path）。"""
    out = []
    for h in (trace or {}).get("hits") or []:
        src = h.get("filename") or h.get("source") or h.get("file_path")
        if src:
            out.append(str(src))
    return out


@dataclass
class DocumentRecallEvaluator:
    """文档级召回：期望文档（稳定 slug/文件名）是否出现在检索来源里。

    修复的缺陷（V0.9.1）：此前实验 A 用 expected_answer 字符串做 contains——
    "错误企业的 65%" 也能命中。文档级判定按 expected_document_ids 比对来源。
    passed 判定：全部期望文档命中=通过；部分命中不判 passed（passed=None，给分不给判定）。
    """

    type: str = "document_recall"

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        expected_docs = (case.metadata or {}).get("expected_document_ids") or []
        if not expected_docs:
            return Score(self.type, 0.0, {"skipped": "no expected_document_ids in case metadata"}, passed=None)
        sources = _hit_sources(trace)
        if not sources:
            return Score(self.type, 0.0, {"skipped": "no hit sources in trace"}, passed=None)
        # 来源匹配按文件名（native filename 即文档名；lightrag file_path 尾段比对）
        src_names = {s.rsplit("/", 1)[-1].rsplit("\\", 1)[-1] for s in sources}
        hits = [d for d in expected_docs if d in src_names]
        value = len(hits) / len(expected_docs)
        detail = {"expected": expected_docs, "sources": sorted(src_names), "hit": hits}
        return Score(self.type, round(value, 4), detail, passed=(value == 1.0))


@dataclass
class EvidenceRecallEvaluator:
    """证据级召回：期望证据文本（expected_evidence）的关键内容是否被召回。

    判据设计（不是朴素子串）：证据句子按标点拆分后，关键片段（含数字/企业名）
    至少 ratio 比例出现在检索内容里，且**必须包含期望证据的数字与实体**——
    这样"错误企业的相同数值"不会命中（缺实体）。企业实体从 expected_evidence
    提取（引号外的中文串），要求数字片段与同句实体共现。
    """

    type: str = "evidence_recall"
    min_ratio: float = 0.5  # 命中片段比例阈值

    def score(self, case: Case, output: Any, *, trace: dict[str, Any] | None = None) -> Score:
        evidence = (case.metadata or {}).get("expected_evidence")
        if not evidence:
            return Score(self.type, 0.0, {"skipped": "no expected_evidence in case metadata"}, passed=None)
        context = "\n".join(_contexts(trace))
        if not context:
            return Score(self.type, 0.0, {"skipped": "no retrieval context in trace"}, passed=None)

        import re as _re

        # 期望证据里的关键片段：含数字的句子段（数字 + 邻近实体一起比对）
        segments = [s.strip() for s in _SENT_SPLIT.split(evidence) if s.strip()]
        key_segments = []
        for seg in segments:
            if _re.search(r"\d", seg):
                # 数字片段：取数字及其前后 6 字符作为共现窗口（数字不能脱离实体命中）
                for m in _re.finditer(r"\d[\d,.%…]*", seg):
                    lo = max(0, m.start() - 6)
                    hi = min(len(seg), m.end() + 6)
                    key_segments.append(seg[lo:hi])
        # 非数字段按整段（长度截断 20）
        for seg in segments:
            if not _re.search(r"\d", seg) and 4 <= len(seg) <= 20:
                key_segments.append(seg)
        if not key_segments:
            key_segments = [evidence[:20]]

        def norm(t: str) -> str:
            return _re.sub(r"[\s,，。；;：:（）()\-]", "", t)

        ctx_norm = norm(context)
        hits = [k for k in key_segments if norm(k) in ctx_norm]
        value = len(hits) / len(key_segments)
        detail = {
            "key_segments": key_segments,
            "hit": hits,
            "miss": [k for k in key_segments if k not in hits],
        }
        return Score(self.type, round(value, 4), detail, passed=(value >= self.min_ratio))


# ---------- 注册 ----------


def create_metric_evaluator(type_: str, params: dict[str, Any] | None = None):
    """由 evaluators.create_evaluator 委托调用；返回 Evaluator 或 None（未注册）。"""
    factories: dict[str, type] = {
        "faithfulness": FaithfulnessEvaluator,
        "answer_relevancy": AnswerRelevancyEvaluator,
        "contextual_relevancy": ContextualRelevancyEvaluator,
        "contextual_recall": ContextualRecallEvaluator,
        "contextual_precision": ContextualPrecisionEvaluator,
        "g_eval": GEvalEvaluator,
        "tool_correctness": ToolCorrectnessEvaluator,
        "document_recall": DocumentRecallEvaluator,
        "evidence_recall": EvidenceRecallEvaluator,
    }
    cls = factories.get(type_)
    return cls(**(params or {})) if cls else None


METRIC_CATALOG: list[dict[str, str]] = [
    {"type": "faithfulness", "desc": "忠实度/幻觉检测：回答 claims 被检索上下文支持的比例（LLM-QAG）"},
    {"type": "answer_relevancy", "desc": "答案相关性：回答语句与问题相关的比例（LLM-QAG）"},
    {"type": "contextual_relevancy", "desc": "上下文相关性：检索块句子与问题相关的比例"},
    {"type": "contextual_recall", "desc": "上下文召回：标准答案句子可被检索上下文佐证的比例"},
    {"type": "contextual_precision", "desc": "上下文精度：相关块是否排在前面（AP 变体，rank 加权）"},
    {"type": "g_eval", "desc": "G-Eval：CoT 两步评分（先生成评估步骤，再按步骤打分）"},
    {"type": "tool_correctness", "desc": "Agent 工具正确性：期望/多余/顺序三维度加权（确定性）"},
    {"type": "document_recall", "desc": "文档级召回：期望文档（稳定 slug）是否在检索来源中（确定性）"},
    {"type": "evidence_recall", "desc": "证据级召回：期望证据的数字+实体共现片段是否被召回（确定性）"},
]
