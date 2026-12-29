"""传导说明生成器：propagate 结构报告 → 业务语言传导说明（BR-03）。

设计（PRD 原则：确定性优先，不走 LLM）：
- 直接/间接：一跳 = 直接担保人（"云岭违约时首先涉及"），两跳及以上 = 间接影响
- 证据链：金额与台账编号从关系证据的 source_text 提取（risk-seed 台账记录），
  没有证据的字段留空不编造
- 措辞合规：潜在风险不得写成已发生损失——统一"可能""若…违约"措辞
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.ontology.models import OntologyInstance
from app.ontology.propagation import propagate

_AMOUNT_RE = re.compile(r"GR-(\d{3})")
_GR_RE = re.compile(r"GR-\d{3}")
_NUM_RE = re.compile(r"([0-9,]+(?:\.[0-9]+)?)\s*万元")


def _extract_evidence(evidence: dict[str, Any] | None) -> dict[str, str | None]:
    """从关系证据里提取台账编号与金额（提不到就 None，不编造）。"""
    if not evidence:
        return {"record": None, "amount": None}
    text = evidence.get("source_text") or ""
    gr = _GR_RE.search(text)
    amount = _NUM_RE.search(text)
    return {
        "record": gr.group(0) if gr else None,
        "amount": amount.group(1) if amount else None,
    }


def explain_exposure(
    db: Session,
    version_id: int,
    instance_id: int,
    *,
    include_kinds: tuple[str, ...] = ("causal_hypothesis", "dependency"),
    max_depth: int = 4,
) -> dict[str, Any]:
    """生成某企业违约时的业务语言传导说明。

    returns:
        root: 起点企业
        statements: [{impact: direct/indirect, counterparty, chain, text,
                      evidence: {record, amount}}]
        summary: 一句话总述（含"未识别到"时的如实表述）
    """
    inst = db.get(OntologyInstance, instance_id)
    if not inst:
        return {"root": None, "statements": [], "summary": "实例不存在"}
    report = propagate(db, version_id, instance_id, max_depth=max_depth, include_kinds=include_kinds)
    root_name = report.root.name

    statements: list[dict[str, Any]] = []
    seen_counterparty: set[str] = set()
    for p in sorted(report.paths, key=lambda x: len(x.path)):
        node = p.path[-1]
        counterparty = node.name
        if counterparty == root_name or counterparty in seen_counterparty:
            continue
        seen_counterparty.add(counterparty)
        chain_names = [n.name for n in p.path]
        depth = len(p.path) - 1
        impact = "direct" if depth == 1 else "indirect"
        ev = _extract_evidence(node.via_evidence or node.evidence)
        if ev["record"] and ev["amount"]:
            record_text = f"台账编号 {ev['record']}，涉及金额 {ev['amount']} 万元"
        elif ev["record"]:
            record_text = "台账编号 " + str(ev["record"])
        else:
            record_text = ""
        if depth == 1:
            text = (
                f"若 {root_name} 违约，{counterparty} 作为直接担保人可能首先承担代偿责任"
                + (f"（{record_text}）" if record_text else "")
                + "。"
            )
        else:
            via = " → ".join(chain_names[:-1])
            text = (
                f"若 {root_name} 违约，风险可能沿 {via} 传导，{counterparty} 受间接影响（第 {depth} 层）"
                + (f"（{record_text}）" if record_text else "")
                + "。"
            )
        statements.append(
            {
                "impact": impact,
                "counterparty": counterparty,
                "chain": " → ".join(chain_names),
                "text": text,
                "evidence": ev,
            }
        )
    if statements:
        n_direct = sum(1 for s in statements if s["impact"] == "direct")
        summary = (
            f"{root_name} 违约时，{n_direct} 家企业作为直接担保人可能首先被涉及，"
            f"{len(statements) - n_direct} 家企业受间接影响。以下为潜在风险传导路径，"
            "非已发生损失。"
        )
    else:
        summary = f"未识别到从 {root_name} 出发的风险传导路径（当前关系类型范围内无出边）。"
    return {"root": root_name, "statements": statements, "summary": summary}
