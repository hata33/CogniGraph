"""规则执行审计（V0.9.2）：BR-06 跨季度复查的地基。

一条记录 = 一次（实例, 规则, 版本, 批次）评估，四态与规则引擎口径一致：
hit / not_hit / missing_data（无法判断，缺数据不冒充安全）/ error。

rule_snapshot 保存当次评估时的 when/then——规则改版后历史判定仍可解释。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.db import Base
from app.ontology import service as svc
from app.ontology.models import InstanceRelation, OntologyInstance, Relation
from app.ontology.rules import RuleSpec, apply_rules, missing_attrs


class RuleEvaluation(Base):
    """规则评估审计记录。批次（batch_id）按季度/版本一次生成一批。"""

    __tablename__ = "rule_evaluations"
    __table_args__ = (Index("ix_rule_eval_batch", "batch_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    batch_id: Mapped[str] = mapped_column(String(32), index=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("ontology_versions.id", ondelete="CASCADE"))
    instance_id: Mapped[int | None] = mapped_column(ForeignKey("ontology_instances.id", ondelete="CASCADE"))
    instance_name: Mapped[str] = mapped_column(String(256))
    rule_id: Mapped[int | None] = mapped_column(ForeignKey("rules.id", ondelete="CASCADE"))
    rule_code: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))  # hit / not_hit / missing_data / error
    facts_used: Mapped[dict] = mapped_column(JSON, default=dict)
    missing_attrs: Mapped[list] = mapped_column(JSON, default=list)
    rule_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)  # 当次 when/then
    label: Mapped[str | None] = mapped_column(String(64))  # 批次标签（如 2026Q3）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(UTC))


def _neighborhood(db: Session, version_id: int, inst: OntologyInstance) -> dict[str, Any]:
    """实例的关系邻域：__out__（出站）/ __in__（入站），relates_to 条件求值用。

    邻居 facts 带实例名（name）与属性（attributes）——子条件用 g.name / g.debt_ratio 访问。
    """
    rel_by_id = {r.id: r for r in db.query(Relation).filter(Relation.version_id == version_id).all()}
    attrs_by_id = {
        i.id: {**(i.attributes or {}), "name": i.name}
        for i in db.query(OntologyInstance).filter(OntologyInstance.version_id == version_id).all()
    }
    out: dict[str, list] = {}
    inn: dict[str, list] = {}
    irs = (
        db.query(InstanceRelation)
        .filter(
            InstanceRelation.version_id == version_id,
            (InstanceRelation.source_id == inst.id) | (InstanceRelation.target_id == inst.id),
        )
        .all()
    )
    for ir in irs:
        rel = rel_by_id.get(ir.relation_id)
        if not rel:
            continue
        other_id = ir.target_id if ir.source_id == inst.id else ir.source_id
        if ir.source_id == inst.id:
            out.setdefault(rel.slug, []).append(attrs_by_id.get(other_id, {}))
        else:
            inn.setdefault(rel.slug, []).append(attrs_by_id.get(other_id, {}))
    return {"__out__": out, "__in__": inn}


def _enterprise_instances(db: Session, version_id: int) -> list[OntologyInstance]:
    return (
        db.query(OntologyInstance)
        .filter(OntologyInstance.version_id == version_id)
        .order_by(OntologyInstance.id)
        .all()
    )


def audit_version(
    db: Session, version_id: int, *, label: str | None = None, data_version_id: int | None = None
) -> dict[str, Any]:
    """对一个版本的全部规则 × 实例跑审计批次。

    版本语义（derive_version 不拷贝实例）：规则版本与数据版本分离——
    审计（规则版本 X 的口径）×（数据版本 Y 的实例与关系）。
    data_version_id 缺省同 version_id（规则与实例同版本的常见情况）。
    记录里 version_id 存规则版本（口径可追溯），instance_id 指向数据版本的实例。
    """
    v = svc.get_version(db, version_id)
    if not v:
        raise svc.OntologyError("version not found", status=404)
    dv = data_version_id or version_id
    batch_id = uuid.uuid4().hex
    rules: list[RuleSpec] = svc.rule_specs_for_version(db, version_id)
    snapshot_by_code = {r.code: {"when": r.when, "then": r.then} for r in rules}
    n = {"hit": 0, "not_hit": 0, "missing_data": 0, "error": 0}
    rows: list[RuleEvaluation] = []
    for inst in _enterprise_instances(db, dv):
        facts = {**(inst.attributes or {}), "name": inst.name, **_neighborhood(db, dv, inst)}
        for spec in rules:
            status, miss, used = "not_hit", [], {}
            miss = missing_attrs(spec.when, facts)
            if miss:
                status = "missing_data"
            else:
                try:
                    hits = apply_rules([spec], facts)
                    if hits:
                        status = "hit"
                        used = hits[0].facts_used
                except Exception:  # noqa: BLE001 — 规则求值异常记 error，不中断批次
                    status = "error"
            n[status] += 1
            rows.append(
                RuleEvaluation(
                    batch_id=batch_id,
                    version_id=version_id,
                    instance_id=inst.id,
                    instance_name=inst.name,
                    rule_id=spec.rule_id,
                    rule_code=spec.code,
                    status=status,
                    facts_used=used,
                    missing_attrs=miss,
                    rule_snapshot=snapshot_by_code.get(spec.code, {}),
                    label=label,
                )
            )
    db.add_all(rows)
    db.commit()
    return {"batch_id": batch_id, "version_id": version_id, "label": label, "n_evaluations": len(rows), "counts": n}


def list_evaluations(db: Session, *, batch_id: str | None = None, version_id: int | None = None) -> list[dict]:
    q = db.query(RuleEvaluation)
    if batch_id:
        q = q.filter(RuleEvaluation.batch_id == batch_id)
    if version_id:
        q = q.filter(RuleEvaluation.version_id == version_id)
    return [
        {
            "batch_id": r.batch_id,
            "version_id": r.version_id,
            "instance_id": r.instance_id,
            "instance_name": r.instance_name,
            "rule_id": r.rule_id,
            "rule_code": r.rule_code,
            "status": r.status,
            "facts_used": r.facts_used,
            "missing_attrs": r.missing_attrs,
            "rule_snapshot": r.rule_snapshot,
            "label": r.label,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in q.order_by(RuleEvaluation.id).all()
    ]
