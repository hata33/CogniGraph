"""季度风险清单服务（PRD BR-02：区分立即处理与持续关注）。

对 published 版本的企业实例应用规则引擎，生成业务人员可复核的分级清单：
- 每家企业列明建议等级、触发条件、关键数值、适用条款及证据出处（PRD BR-02）
- 缺少关键数据的企业进 review_required，不判安全（PRD 验收底线）
- 系统建议与人工决定分离：suggested_actions 仅是建议，正式认定需会中确认
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.ontology import service as svc
from app.ontology.models import Evidence, OntologyInstance
from app.ontology.propagation import propagate
from app.ontology.rules import RuleSpec


@dataclass
class EnterpriseReview:
    """单家企业的评审结论：清单的一行。"""

    name: str
    level: str  # HIGH / MEDIUM / INFO / REVIEW_REQUIRED
    period: str | None
    rule_hits: list[dict[str, Any]] = field(default_factory=list)  # 命中条款（含依据与数值）
    evidence: list[dict[str, Any]] = field(default_factory=list)  # 数值出处
    suggested_actions: list[dict[str, Any]] = field(default_factory=list)  # 系统建议（需人工确认）
    missing_attrs: list[str] = field(default_factory=list)  # 缺数据 → 待补件
    guarantee_exposure: list[dict[str, Any]] = field(default_factory=list)  # 关联担保敞口

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "level": self.level,
            "period": self.period,
            "rule_hits": self.rule_hits,
            "evidence": self.evidence,
            "suggested_actions": self.suggested_actions,
            "missing_attrs": self.missing_attrs,
            "guarantee_exposure": self.guarantee_exposure,
        }


_LEVEL_ORDER = {"HIGH": 0, "MEDIUM": 1, "INFO": 2, "REVIEW_REQUIRED": 3}

# 清单按等级排序时 REVIEW_REQUIRED 放在最后（先处理确定风险，再处理待补件）
LEVELS = ("HIGH", "MEDIUM", "INFO", "REVIEW_REQUIRED")


def _enterprise_instances(db: Session, version_id: int) -> list[OntologyInstance]:
    """取 Enterprise 概念的实例（seed 的风险知识以该概念标识被投企业）。"""
    from app.ontology.models import Concept

    ents = db.query(Concept).filter(Concept.version_id == version_id, Concept.slug == "Enterprise").all()
    if not ents:
        return []
    ids = {c.id for c in ents}
    return (
        db.query(OntologyInstance)
        .filter(OntologyInstance.version_id == version_id, OntologyInstance.concept_id.in_(ids))
        .order_by(OntologyInstance.id)
        .all()
    )


def _evidence_ref(ev: Evidence | None) -> dict[str, Any] | None:
    if not ev:
        return None
    return {"source_text": ev.source_text, "extraction_method": ev.extraction_method}


def _hit_summary(hit: Any) -> dict[str, Any]:
    return {
        "code": hit.code,
        "name": hit.name,
        "level": hit.level,
        "message": hit.message,
        "matched": hit.matched,  # 触发条件（如 debt_ratio > 0.75）
        "facts_used": hit.facts_used,  # 关键数值
        "then": hit.then,  # 含 basis 条款依据
    }


def _missing_for_rules(rules: list[RuleSpec], facts: dict) -> set[str]:
    """收集使任何规则无法判断的缺失属性（→ 待补件，不判安全）。"""
    from app.ontology.rules import missing_attrs

    out: set[str] = set()
    for r in rules:
        if not r.enabled:
            continue
        out.update(missing_attrs(r.when, facts))
    return out


def _guarantee_exposure(db: Session, version_id: int, inst: OntologyInstance) -> list[dict[str, Any]]:
    """该企业的担保敞口：它为谁担保（正向）、谁为它担保（反向，代偿责任来源）。"""
    from app.ontology.models import InstanceRelation, Relation

    out: list[dict[str, Any]] = []
    rel_by_id = {r.id: r for r in db.query(Relation).filter(Relation.version_id == version_id).all()}
    irs = (
        db.query(InstanceRelation)
        .filter(
            InstanceRelation.version_id == version_id,
            (InstanceRelation.source_id == inst.id) | (InstanceRelation.target_id == inst.id),
        )
        .all()
    )
    name_by_id = {i.id: i.name for i in _enterprise_instances(db, version_id)}
    for ir in irs:
        rel = rel_by_id.get(ir.relation_id)
        if not rel or rel.slug not in ("guarantees", "risk_exposure_to"):
            continue
        direction = "provides" if ir.source_id == inst.id else "receives"
        other_id = ir.target_id if ir.source_id == inst.id else ir.source_id
        out.append(
            {
                "relation": rel.name,
                "direction": direction,
                "counterparty": name_by_id.get(other_id, f"instance#{other_id}"),
                "evidence": _evidence_ref(ir.evidence),
            }
        )
    return out


def build_review(db: Session, version_id: int) -> dict[str, Any]:
    """生成季度风险清单。要求版本已发布（业务口径冻结后才能出正式清单）。"""
    v = svc.get_version(db, version_id)
    if not v:
        raise svc.OntologyError("version not found", status=404)
    if v.status != "published":
        raise svc.OntologyError(
            f"版本 {v.version_label} 状态为 {v.status}，风险清单只基于 published 版本生成", status=409
        )

    rules = svc.rule_specs_for_version(db, version_id)
    rows: list[EnterpriseReview] = []
    for inst in _enterprise_instances(db, version_id):
        facts = dict(inst.attributes or {})
        hits = svc.apply_rules_for_version(db, version_id, facts)
        row = EnterpriseReview(
            name=inst.name,
            level="INFO",
            period=facts.get("period"),
            evidence=[e for e in [_evidence_ref(inst.evidence)] if e],
        )
        for h in hits:
            row.rule_hits.append(_hit_summary(h))
            if h.level == "HIGH" and _LEVEL_ORDER.get(h.level, 9) < _LEVEL_ORDER[row.level]:
                row.level = "HIGH"
            elif h.level == "MEDIUM" and _LEVEL_ORDER[row.level] > 1:
                row.level = "MEDIUM"
            then = h.then or {}
            row.suggested_actions.append(
                {
                    "action": then.get("action"),
                    "deadline_workdays": then.get("deadline_workdays"),
                    "basis": then.get("basis"),
                    "note": "系统建议，需会中人工确认",
                }
            )
        missing = sorted(_missing_for_rules(rules, facts))
        if missing:
            row.missing_attrs = missing
            if not row.rule_hits:  # 无任何命中且缺数据 → 待补件，不得判安全
                row.level = "REVIEW_REQUIRED"
        row.guarantee_exposure = _guarantee_exposure(db, version_id, inst)
        rows.append(row)

    rows.sort(key=lambda r: _LEVEL_ORDER.get(r.level, 9))
    counts = {lv: sum(1 for r in rows if r.level == lv) for lv in LEVELS}
    return {
        "version_id": version_id,
        "version_label": v.version_label,
        "n_enterprises": len(rows),
        "level_counts": counts,
        "enterprises": [r.to_dict() for r in rows],
        # PRD：潜在风险不得写成已发生损失——清单是建议，认定走会中复核
        "disclaimer": "系统建议清单，风险认定与处置须经季度评审人工确认",
    }


def build_exposure_report(db: Session, version_id: int, instance_id: int) -> dict[str, Any]:
    """担保传导说明（BR-03）：从某企业出发的传导路径，区分直接与间接影响。"""
    report = propagate(
        db, version_id, instance_id, max_depth=4, include_kinds=("causal_hypothesis", "dependency")
    )
    d = report.to_dict()
    for p in d["paths"]:
        p["impact"] = "direct" if len(p["path"]) == 2 else "indirect"
    return d
