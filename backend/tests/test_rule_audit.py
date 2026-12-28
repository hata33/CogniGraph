"""规则执行审计（rule_evaluations）：BR-06 跨季度复查的地基。

PRD BR-06 要求区分新增风险、持续风险、已解除风险——前提是每个季度
「哪个实例被哪条规则（哪个版本）判定为什么结果」有完整记录。
当前 apply_rules_for_version 是纯函数式调用，判定结果不留痕。

审计记录语义：
- 一条记录 = 一次（实例, 规则, 版本, 批次）评估
- 状态四态与评估口径一致：hit / not_hit / missing_data（无法判断）/ error
- missing_data 记录缺失属性清单——缺数据不冒充安全，与规则引擎语义对齐
- 版本快照字段记下当次规则 when/then——规则改版后历史判定仍可解释
"""

import pytest

from app.ontology import audit as audit_mod
from app.ontology import service as svc
from examples.enterprise_risk.scripts.seed_risk_knowledge import seed_risk_knowledge


@pytest.fixture
def risk(db):
    _, vid, idx = seed_risk_knowledge(db)
    return vid, idx


def test_audit_batch_records_all_enterprises(db, risk):
    """seed 后跑一次审计批次：6 家企业 × 3 条规则 = 18 条记录，四态如实。"""
    vid, idx = risk
    batch = audit_mod.audit_version(db, vid)
    rows = audit_mod.list_evaluations(db, batch_id=batch["batch_id"])
    assert len(rows) == 6 * 3  # 6 实例 × 3 规则（high-debt / watch-debt / industry-exception）
    # 新能源：HIGH_DEBT hit，WATCH not_hit，EXCEPTION not_hit
    solar = [r for r in rows if r["instance_name"] == "晨曦新能源有限公司"]
    by_code = {r["rule_code"]: r for r in solar}
    assert by_code["FINANCIAL_RISK_HIGH_DEBT"]["status"] == "hit"
    assert by_code["FINANCIAL_RISK_WATCH"]["status"] == "not_hit"
    # hit 记录保留关键事实供复核
    assert by_code["FINANCIAL_RISK_HIGH_DEBT"]["facts_used"]["debt_ratio"] == 0.78


def test_audit_missing_data_honest(db, risk):
    """缺数据实例：missing_data 状态 + 缺失属性清单，不冒充 not_hit。"""
    vid, _ = risk
    # 派生 draft，加缺数据企业，发布，审计
    from app.ontology.models import Concept

    draft = svc.derive_version(db, svc.get_version(db, vid).ontology_id, notes="audit 缺数据", created_by=None)
    ent_c = db.query(Concept).filter(Concept.version_id == draft.id, Concept.slug == "Enterprise").one()
    svc.create_instance(db, draft.id, {"concept_id": ent_c.id, "name": "缺数据企业", "attributes": {}})
    svc.publish_version(db, draft.id, published_by="test")

    batch = audit_mod.audit_version(db, draft.id)
    rows = audit_mod.list_evaluations(db, batch_id=batch["batch_id"])
    miss = [r for r in rows if r["instance_name"] == "缺数据企业" and r["rule_code"] == "FINANCIAL_RISK_HIGH_DEBT"]
    assert len(miss) == 1
    assert miss[0]["status"] == "missing_data"
    assert "debt_ratio" in (miss[0]["missing_attrs"] or [])


def test_audit_snapshot_keeps_rule_definition(db, risk):
    """版本快照：规则改版后，历史审计记录里的 when/then 仍可解释当次判定。"""
    vid, _ = risk
    batch = audit_mod.audit_version(db, vid)
    rows = audit_mod.list_evaluations(db, batch_id=batch["batch_id"])
    hit = next(r for r in rows if r["status"] == "hit" and r["rule_code"] == "FINANCIAL_RISK_HIGH_DEBT")
    assert hit["rule_snapshot"]["when"] == {"attr": "debt_ratio", "op": ">", "value": 0.75}
    assert "第五条" in hit["rule_snapshot"]["then"]["basis"]


def test_audit_batches_distinguish_quarters(db, risk):
    """BR-06 前置：两个批次（两个季度版本）可按版本区分查询。"""
    vid, idx = risk
    b1 = audit_mod.audit_version(db, vid, label="2026Q3")
    # 同版本再跑一批（模拟下季度同口径复核）
    b2 = audit_mod.audit_version(db, vid, label="2026Q4")
    assert b1["batch_id"] != b2["batch_id"]
    rows_q3 = audit_mod.list_evaluations(db, batch_id=b1["batch_id"])
    rows_q4 = audit_mod.list_evaluations(db, batch_id=b2["batch_id"])
    assert len(rows_q3) == len(rows_q4) == 18
    # 跨批次对比：同实例同规则状态一致（数据未变）
    key = ("晨曦新能源有限公司", "FINANCIAL_RISK_HIGH_DEBT")
    s3 = {(r["instance_name"], r["rule_code"]): r["status"] for r in rows_q3}
    s4 = {(r["instance_name"], r["rule_code"]): r["status"] for r in rows_q4}
    assert s3[key] == s4[key] == "hit"


def test_audit_relates_to_out_relation(db, risk):
    """邻域注入服务：audit 时实例的出站关系进 __out__，relates_to 规则可命中。"""
    vid, _ = risk
    # 用第十三条做一条规则挂到版本上再审计
    draft = svc.derive_version(db, svc.get_version(db, vid).ontology_id, notes="加十三条", created_by=None)
    svc.create_rule(
        db,
        draft.id,
        {
            "slug": "article-13",
            "code": "POLICY_ARTICLE_13",
            "name": "高风险企业不得新增对外担保",
            "when": {
                "all": [
                    {"attr": "debt_ratio", "op": ">", "value": 0.75},
                    {"relates_to": {"relation": "guarantees", "as": "g",
                     "where": {"attr": "g.debt_ratio", "op": "exists"}}},
                ],
            },
            "then": {"level": "HIGH", "action": "BLOCK_NEW_GUARANTEE"},
            "kind": "threshold",
        },
    )
    svc.publish_version(db, draft.id, published_by="test")
    # 版本语义：draft（新口径）× 原 published 版本的实例与关系（derive 不拷贝实例）
    batch = audit_mod.audit_version(db, draft.id, data_version_id=vid)
    rows = audit_mod.list_evaluations(db, batch_id=batch["batch_id"])
    # 新能源（HIGH + 有出站担保 GR-001）→ 命中十三条
    solar13 = next(
        r for r in rows if r["instance_name"] == "晨曦新能源有限公司" and r["rule_code"] == "POLICY_ARTICLE_13"
    )
    assert solar13["status"] == "hit"
    # 生物医药（非 HIGH）→ 不命中
    bio13 = next(
        r for r in rows if r["instance_name"] == "晨曦生物医药有限公司" and r["rule_code"] == "POLICY_ARTICLE_13"
    )
    assert bio13["status"] == "not_hit"
