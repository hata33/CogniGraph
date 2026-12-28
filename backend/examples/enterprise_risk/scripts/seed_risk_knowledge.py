"""把 PRD 首期业务验收案例所需的结构化知识导入本体库（可重复执行）。

用途：V0.9.3 企业风险 Demo 的数据层。PRD（docs/09-prd.md）要求业务结论
可核查——因此制度条款编码为确定性规则，财报数值编码为企业实例，担保
台账编码为实例关系，每条都挂证据指向虚构来源文档。

数据与 backend/examples/enterprise_risk/documents/ 中的虚构材料一一对应：
- 04-chenxi-policy-investment.md   → 规则（第五/六/七/二十一条）
- 02/05/06/07/08-*-q3-financials.md → 企业实例（资产负债率等）
- 09-group-guarantee-ledger.md     → 担保关系 GR-001~GR-005

确定性优先（PRD 原则：能用代码确定计算的事情，不要让大模型猜）：
所有判定走规则引擎，不走 LLM。行业例外（融资租赁）不静默放过——
scope 排除后由专门的例外规则显式提示人工复核。

用法（backend 目录）：
    python -m examples.enterprise_risk.scripts.seed_risk_knowledge
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.ontology import service as svc
from app.ontology.models import Ontology, OntologyInstance, OntologyVersion

ONTOLOGY_SLUG = "post-investment-risk"
DOC_POLICY = "04-chenxi-policy-investment.md"
DOC_LEDGER = "09-group-guarantee-ledger.md"

# 企业实例：attributes 与各 Q3 财报文档一致（比例统一为小数）。
# industry 供规则 scope 使用；policy_version 记录适用制度（BR-02 要求标明报告期与制度版本）。
ENTERPRISES: list[dict[str, Any]] = [
    {
        "name": "晨曦新能源有限公司",
        "aliases": ["chenxi-solar", "晨曦新能源"],
        "industry": "制造业",
        "source": "02-chenxi-solar-q3-financials.md",
        "attributes": {"debt_ratio": 0.78, "debt_ratio_prev": 0.661, "period": "2026Q3"},
    },
    {
        "name": "晨曦精密制造有限公司",
        "aliases": ["chenxi-precision", "晨曦精密制造"],
        "industry": "制造业",
        "source": "03-chenxi-precision-q3-financials.md",
        "attributes": {"debt_ratio": 0.621, "debt_ratio_prev": 0.598, "period": "2026Q3"},
    },
    {
        "name": "晨曦物流有限公司",
        "aliases": ["chenxi-logistics", "晨曦物流"],
        "industry": "物流业",
        "source": "05-chenxi-logistics-q3-financials.md",
        "attributes": {"debt_ratio": 0.58, "debt_ratio_prev": 0.57, "period": "2026Q3"},
    },
    {
        "name": "晨曦生物医药有限公司",
        "aliases": ["chenxi-biopharm", "晨曦生物医药"],
        "industry": "医药",
        "source": "06-chenxi-biopharm-q3-financials.md",
        "attributes": {"debt_ratio": 0.664, "debt_ratio_prev": 0.605, "period": "2026Q3"},
    },
    {
        "name": "云岭新材料有限公司",
        "aliases": ["yunling-materials", "云岭新材料"],
        "industry": "制造业",
        "source": "07-yunling-materials-q3-financials.md",
        "attributes": {"debt_ratio": 0.784, "debt_ratio_prev": 0.71, "period": "2026Q3"},
    },
    {
        "name": "晨曦融资租赁有限公司",
        "aliases": ["chenxi-leasing", "晨曦融资租赁"],
        "industry": "金融业",
        "source": "08-chenxi-leasing-q3-financials.md",
        "attributes": {"debt_ratio": 0.81, "debt_ratio_prev": 0.795, "period": "2026Q3"},
    },
]

# 担保台账（09-group-guarantee-ledger.md GR-001~GR-005），方向：source 为担保方。
GUARANTEES: list[dict[str, Any]] = [
    {"record": "GR-001", "source": "晨曦新能源有限公司", "target": "晨曦精密制造有限公司", "amount": 2000},
    {"record": "GR-002", "source": "晨曦精密制造有限公司", "target": "云岭新材料有限公司", "amount": 3500},
    {"record": "GR-003", "source": "晨曦控股", "target": "晨曦新能源有限公司", "amount": 8000},
    {"record": "GR-004", "source": "晨曦控股", "target": "云岭新材料有限公司", "amount": 5000},
    {"record": "GR-005", "source": "晨曦控股", "target": "晨曦生物医药有限公司", "amount": 2000},
]

# 制度条款 → 确定性规则（04-chenxi-policy-investment.md）。
# scope.industry 排除金融业：融资租赁按第二十一条行业口径单独核实。
RULES: list[dict[str, Any]] = [
    {
        "slug": "high-debt",
        "code": "FINANCIAL_RISK_HIGH_DEBT",
        "name": "资产负债率高风险预警",
        "when": {"attr": "debt_ratio", "op": ">", "value": 0.75},
        "then": {
            "level": "HIGH",
            "action": "SPECIAL_ANALYSIS_REQUIRED",
            "deadline_workdays": 10,
            "basis": "《对外投资管理办法》第五条（一）：季度末资产负债率超过 75%；"
            "第七条：高风险企业须在季度结束后 10 个工作日内完成专项分析报告",
            "message": "资产负债率超过 75% 预警线，按第五条应列为高风险企业；"
            "按第七条须在季度结束后 10 个工作日内完成专项分析报告（系统建议，需人工确认）",
        },
        "scope": {"industry": ["制造业", "物流业", "医药", "其他"]},
        "priority": 10,
    },
    {
        "slug": "watch-debt",
        "code": "FINANCIAL_RISK_WATCH",
        "name": "资产负债率重点关注",
        "when": {"attr": "debt_ratio", "op": "between", "value": [0.65, 0.75]},
        "then": {
            "level": "MEDIUM",
            "action": "WATCH",
            "basis": "《对外投资管理办法》第六条（一）：资产负债率在 65% 至 75% 之间",
            "message": "资产负债率落入重点关注区间，列为重点关注企业",
        },
        "scope": {"industry": ["制造业", "物流业", "医药", "其他"]},
        "priority": 20,
    },
    {
        "slug": "industry-exception",
        "code": "FINANCIAL_RISK_INDUSTRY_EXCEPTION",
        "name": "金融行业口径例外复核",
        "when": {"attr": "debt_ratio", "op": ">", "value": 0.75},
        "then": {
            "level": "MEDIUM",
            "action": "MANUAL_REVIEW",
            "basis": "《对外投资管理办法》第二十一条：金融类企业按行业口径另行核实",
            "message": "负债率超过集团一般预警线，但金融业以杠杆经营为常态，"
            "按第二十一条须以行业标准核实后再认定风险等级——请人工复核，不得直接判为高风险",
        },
        "scope": {"industry": ["金融业"]},
        "priority": 15,
    },
]

# 担保关系类型：kind=dependency（现有本体元模型无 guarantee 种类，担保本质是
# 「担保方财务状况影响其履约能力」的责任依赖），propagation 需显式 include 才参与传导
GUARANTEE_RELATION = {
    "slug": "guarantees",
    "name": "提供担保",
    "kind": "dependency",
    "domain": "Enterprise",
    "range": "Enterprise",
}

# 风险敞口关系（反向边）：被担保方违约 → 担保方承担代偿责任。
# propagate 沿出边扩展，因此「云岭违约影响谁」需要 违约方→担保方 方向的边；
# 正向 guarantees 边保留台账原始方向（谁为谁担保），两者不可混用。
RISK_EXPOSURE_RELATION = {
    "slug": "risk_exposure_to",
    "name": "违约风险敞口指向",
    "kind": "dependency",
    "domain": "Enterprise",
    "range": "Enterprise",
}


def _ensure_ontology(db: Session) -> tuple[Ontology, OntologyVersion]:
    """取已有本体（或新建），复用其 draft；没有 draft 时派生新版本。"""
    o = db.query(Ontology).filter(Ontology.slug == ONTOLOGY_SLUG).first()
    if not o:
        o = svc.create_ontology(
            db,
            name="投后风险管理",
            slug=ONTOLOGY_SLUG,
            description="PRD 首期场景：投后风险识别、担保传导与处置跟踪",
            domain="投后风险管理",
            created_by=None,
        )
    draft = (
        db.query(OntologyVersion)
        .filter(OntologyVersion.ontology_id == o.id, OntologyVersion.status == "draft")
        .first()
    )
    if not draft:
        draft = svc.derive_version(db, o.id, notes="seed_risk_knowledge 更新", created_by=None)
    return o, draft


def _clear_seeded(db: Session, version_id: int) -> None:
    """幂等：清掉本脚本之前写入的实例、关系、规则、概念与证据（slug/前缀标识）。"""
    from app.ontology.models import Attribute, Concept, Evidence, InstanceRelation, OntologyInstance, Relation, Rule

    PREFIX = "risk-seed:"
    insts = (
        db.query(OntologyInstance)
        .filter(OntologyInstance.version_id == version_id, OntologyInstance.external_id.like(f"{PREFIX}%"))
        .all()
    )
    ids = [i.id for i in insts]
    if ids:
        db.query(InstanceRelation).filter(
            InstanceRelation.version_id == version_id,
            (InstanceRelation.source_id.in_(ids) | InstanceRelation.target_id.in_(ids)),
        ).delete(synchronize_session=False)
    for i in insts:
        db.delete(i)
    # 本脚本创建的规则与关系类型（slug 固定）
    db.query(Rule).filter(Rule.version_id == version_id, Rule.code.in_([r["code"] for r in RULES])).delete(
        synchronize_session=False
    )
    db.query(Relation).filter(
        Relation.version_id == version_id,
        Relation.slug.in_([GUARANTEE_RELATION["slug"], RISK_EXPOSURE_RELATION["slug"]]),
    ).delete(synchronize_session=False)
    # 本脚本创建的概念及其属性
    for c in db.query(Concept).filter(Concept.version_id == version_id, Concept.slug == "Enterprise").all():
        db.query(Attribute).filter(Attribute.concept_id == c.id).delete(synchronize_session=False)
        db.delete(c)
    db.query(Evidence).filter(
        Evidence.version_id == version_id, Evidence.source_text.like("%risk-seed%"),
    ).delete(synchronize_session=False)
    db.flush()


def seed_risk_knowledge(db: Session) -> tuple[Ontology, int, dict[str, Any]]:
    """导入风险知识。可重复执行（幂等）。返回 (ontology, version_id, 索引)。"""
    o, version = _ensure_ontology(db)
    vid = version.id
    _clear_seeded(db, vid)

    # ---- 概念与属性 ----
    ent = svc.create_concept(db, vid, {"slug": "Enterprise", "name": "被投企业"})
    _ = svc.add_attribute(
        db, vid, ent.id, {"slug": "debt_ratio", "name": "资产负债率", "datatype": "percent", "max_value": 1}
    )
    _ = svc.add_attribute(db, vid, ent.id, {"slug": "period", "name": "报告期", "datatype": "string"})
    _ = svc.add_attribute(db, vid, ent.id, {"slug": "industry", "name": "行业", "datatype": "string"})
    rel = svc.create_relation(db, vid, {**GUARANTEE_RELATION, "domain_id": ent.id, "range_id": ent.id})
    rel_exposure = svc.create_relation(
        db, vid, {**RISK_EXPOSURE_RELATION, "domain_id": ent.id, "range_id": ent.id}
    )

    # ---- 证据（指向虚构来源文档，供核查） ----
    _ = svc.create_evidence(
        db,
        {
            "version_id": vid,
            "source_text": "risk-seed: 04-chenxi-policy-investment.md 第五/六/七/二十一条",
            "extraction_method": "manual",
        },
    )

    # ---- 规则（制度条款） ----
    for r in RULES:
        svc.create_rule(db, vid, {**r, "kind": "threshold"})

    # ---- 企业实例 ----
    instances: dict[str, OntologyInstance] = {}
    for e in ENTERPRISES:
        ev = svc.create_evidence(
            db,
            {
                "version_id": vid,
                "source_text": (
                    f"risk-seed: {e['source']} 资产负债率"
                    f" {e['attributes']['debt_ratio']:.1%}（{e['attributes']['period']}）"
                ),
                "extraction_method": "manual",
            },
        )
        inst = svc.create_instance(
            db,
            vid,
            {
                "concept_id": ent.id,
                "external_id": f"risk-seed:{e['aliases'][0]}",
                "name": e["name"],
                "attributes": {**e["attributes"], "industry": e["industry"], "aliases": e["aliases"]},
                "evidence_id": ev.id,
            },
        )
        instances[e["name"]] = inst

    # ---- 担保关系（GR 台账） ----
    guarantee_relations: list[dict[str, Any]] = []
    for g in GUARANTEES:
        src, tgt = instances.get(g["source"]), instances.get(g["target"])
        if not src or not tgt:
            # 台账中的晨曦控股是集团自身，不在被投企业清单内——关系照建不进企业实例，
            # 这里跳过并如实记录（缺主体不虚构）
            continue
        # 每条关系挂自己的台账记录证据（编号+金额+方向），供传导说明精确引用
        ev_gr = svc.create_evidence(
            db,
            {
                "version_id": vid,
                "source_text": (
                    f"risk-seed: 09-group-guarantee-ledger.md {g['record']}："
                    f"{g['source']} 为 {g['target']} 担保 {g['amount']:,} 万元（连带责任保证）"
                ),
                "extraction_method": "manual",
            },
        )
        # 正向边：台账原始方向（谁为谁担保）
        _ = svc.create_instance_relation(
            db,
            vid,
            {"relation_id": rel.id, "source_id": src.id, "target_id": tgt.id, "evidence_id": ev_gr.id},
        )
        # 反向边：违约风险敞口（被担保方违约 → 担保方代偿），供传导分析沿出边扩展
        _ = svc.create_instance_relation(
            db,
            vid,
            {"relation_id": rel_exposure.id, "source_id": tgt.id, "target_id": src.id, "evidence_id": ev_gr.id},
        )
        guarantee_relations.append(
            {"record": g["record"], "source": src.name, "target": tgt.name, "amount": g["amount"], "evidence": True}
        )

    svc.publish_version(db, vid, published_by="seed_risk_knowledge")
    idx = {
        "instances": instances,
        "guarantee_relations": guarantee_relations,
        "rules": [r["code"] for r in RULES],
    }
    return o, vid, idx


def main() -> None:
    from app.core.db import SessionLocal

    db = SessionLocal()
    try:
        o, vid, idx = seed_risk_knowledge(db)
        print(f"ontology={o.slug} version_id={vid}")
        print(f"instances={len(idx['instances'])} guarantees={len(idx['guarantee_relations'])} rules={idx['rules']}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
