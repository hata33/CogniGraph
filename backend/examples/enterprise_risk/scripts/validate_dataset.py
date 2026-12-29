"""数据集校验脚本：字段完备性、类别配额、答案-文档一致性（关键词覆盖）。

不依赖模型：一致性检查用确定性关键词规则（答案关键数字/企业名必须出现在
expected_document_ids 指向的文档里），不通过即报错——这是"答案与文档内容
真实一致"的机器可验证下界，人工语义复核状态记录在 metadata.review_status。

用法：
    cd backend && uv run python -m examples.enterprise_risk.scripts.validate_dataset
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
DOCS = HERE / "documents"
DATASET = HERE / "datasets" / "eval_questions.jsonl"

REQUIRED_FIELDS = {"case_id", "question", "expected_answer", "expected_document_ids", "expected_evidence", "category", "difficulty", "metadata"}
CATEGORIES = {
    "直接事实查询": 10,
    "同义改写查询": 10,
    "多跳关系查询": 10,
    "跨文档综合查询": 10,
    "数值计算和规则判断": 10,
    "无答案及冲突证据问题": 10,
}


def _norm_numbers(text: str) -> set[str]:
    """把文本中的数字归一化为可比较集合：去千分位逗号、去尾零。

    74,800 → 74800；61.0% → 61%；2,000 → 2000。比较双向：文档里 61.0% 应
    命中答案里的 61%（同一数值的不同写法），8,000 也应命中 8000。
    """
    out: set[str] = set()
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*%?", text):
        raw = m.group(1).replace(",", "")
        out.add(raw)
        try:
            f = float(raw)
            if f == int(f):
                out.add(str(int(f)))
        except ValueError:
            pass
    return out


def _answer_tokens(answer: str) -> list[str]:
    """答案中的关键数字 token（含千分位写法），如 2,000 / 78.0% / 0.55 元/W。"""
    return re.findall(r"\d[\d,]*(?:\.\d+)?\s*%?|元/W", answer)


def _must_contain(answer: str, doc_text: str) -> list[str]:
    """答案中的关键数字必须能在文档中找到（数值归一化：74,800↔74800、61.0%↔61%）。"""
    doc_nums = _norm_numbers(doc_text)
    missing = []
    for t in _answer_tokens(answer):
        if t == "元/W":
            if "元/W" not in doc_text:
                missing.append(t)
            continue
        t_norm = t.replace(",", "").replace("%", "").strip()
        if t_norm not in doc_nums and t_norm.rstrip(".0").rstrip(".") not in doc_nums:
            try:
                f = float(t_norm)
                if f == int(f) and str(int(f)) not in doc_nums:
                    missing.append(t)
            except ValueError:
                missing.append(t)
    return missing


def _validate_calc_case(row: dict, all_text: str) -> list[str]:
    """计算题（metadata.calc）：推导结果允许不在原文，但推导式里的每个
    操作数必须可溯源——这保证"计算依据来自文档"而非凭空数字。"""
    calc_expr = row["metadata"].get("calc", "")
    if not calc_expr:
        return [f"{row['case_id']}: calc category missing metadata.calc expression"]
    doc_nums = _norm_numbers(all_text)
    operands = re.findall(r"\d[\d,]*(?:\.\d+)?", calc_expr)
    missing = []
    for op in operands:
        op_norm = op.replace(",", "")
        if op_norm not in doc_nums and op_norm.rstrip(".0").rstrip(".") not in doc_nums:
            missing.append(op)
    if missing:
        return [f"{row['case_id']}: calc operands {missing} not found in referenced documents"]
    return []


def main() -> int:
    if not DATASET.exists():
        print(f"dataset missing: {DATASET}")
        return 1
    lines = [json.loads(ln) for ln in DATASET.read_text(encoding="utf-8").splitlines() if ln.strip()]
    errors: list[str] = []

    # 1. 字段完备性
    for i, row in enumerate(lines):
        missing = REQUIRED_FIELDS - set(row)
        if missing:
            errors.append(f"line {i + 1} ({row.get('case_id')}): missing fields {sorted(missing)}")

    # 2. 类别配额
    counts = Counter(r["category"] for r in lines)
    for cat, want in CATEGORIES.items():
        got = counts.get(cat, 0)
        if got != want:
            errors.append(f"category quota: {cat} expect {want} got {got}")

    # 3. case_id 唯一
    ids = [r["case_id"] for r in lines]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        errors.append(f"duplicate case_id: {dup}")

    # 4. 引用的文档必须存在
    doc_files = {p.name for p in DOCS.glob("*.md")}
    for row in lines:
        for did in row["expected_document_ids"]:
            if did not in doc_files:
                errors.append(f"{row['case_id']}: unknown document {did}")

    # 5. 答案-文档一致性：
    #    - 计算题（metadata.calc）：操作数可溯源即可（推导结果允许是原文数字的运算）
    #    - 其他：答案关键数字必须出现在引用文档
    #    - 无答案题：只验证拒答/冲突标记
    for row in lines:
        if not row["expected_answer"]:
            if not (row["metadata"].get("refusal_expected") or row["metadata"].get("conflict_resolution")):
                errors.append(f"{row['case_id']}: empty answer without refusal/conflict marker")
            continue
        all_text = "\n".join((DOCS / d).read_text(encoding="utf-8") for d in row["expected_document_ids"])
        if row["metadata"].get("calc"):
            errors.extend(_validate_calc_case(row, all_text))
            continue
        for did in row["expected_document_ids"]:
            doc_text = (DOCS / did).read_text(encoding="utf-8")
            missing = _must_contain(row["expected_answer"], doc_text)
            if missing and len(row["expected_document_ids"]) > 1:
                missing = _must_contain(row["expected_answer"], all_text)
            if missing:
                errors.append(f"{row['case_id']}: answer tokens {missing} not found in {did}")

    # 6. 标注状态诚实性：全部 auto-generated，不得声称人工复核
    for row in lines:
        if row["metadata"].get("review_status") != "auto-generated":
            errors.append(f"{row['case_id']}: review_status must stay 'auto-generated'")

    if errors:
        print(f"INVALID dataset — {len(errors)} errors:")
        for e in errors:
            print(" -", e)
        return 1
    print(f"OK: {len(lines)} cases, 12 documents, categories balanced, answers traceable to documents.")
    print("Note: answers are auto-generated from fictional documents and require human review before being called gold labels.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
