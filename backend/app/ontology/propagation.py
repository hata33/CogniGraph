"""风险传导分析（Reasoning Engine 核心）。

沿实例关系图（优先 causal_hypothesis 传导假设）从起始实例做 BFS 路径扩展，
每个节点用本体规则引擎做确定性判定，产出带证据与置信度的传导链——
即 08-positioning 的示例：订单下降 → 收入下降 → 利润承压 → 现金流 → 偿债风险。

设计要点：
1. 传导假设 ≠ 因果：路径整体置信度 = 各段 confidence 连乘（衰减），结论措辞由
   上游（LLM 报告生成）依据 path_type（hypothesis_chain / observed）降级
2. 每个节点独立应用规则：命中则该节点标记触发等级——传导链是"在哪一环触发了什么预警"
3. 事实缺失不是风险：节点无规则命中且无下行扩展时记为 leaf_unverified
4. 纯确定性计算，不走 LLM（能用代码确定计算的不要让模型猜）
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.ontology import service as svc
from app.ontology.models import (
    INSTANCE_RELATION_KINDS,
    InstanceRelation,
    OntologyInstance,
    Relation,
)


@dataclass
class PropagationNode:
    instance_id: int
    name: str
    concept_slug: str
    depth: int
    # 经由哪条关系到达（root 为 None）
    via_relation: str | None = None
    via_kind: str | None = None
    confidence_edge: float | None = None  # 该段传导假设的置信度
    rule_hits: list[dict[str, Any]] = field(default_factory=list)  # 命中的规则（规则引擎结果）
    evidence: dict[str, Any] | None = None  # 实例自身证据（如财报出处）
    via_evidence: dict[str, Any] | None = None  # 经由边的证据（如担保台账 GR 记录）

    def to_dict(self) -> dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "name": self.name,
            "concept_slug": self.concept_slug,
            "depth": self.depth,
            "via_relation": self.via_relation,
            "via_kind": self.via_kind,
            "confidence_edge": self.confidence_edge,
            "rule_hits": self.rule_hits,
            "evidence": self.evidence,
            "via_evidence": self.via_evidence,
        }


@dataclass
class PropagationPath:
    node: PropagationNode
    path: list[PropagationNode]  # 从 root 到该节点的完整链
    path_confidence: float | None  # 各段 confidence 连乘；含 observed 段则不受影响
    triggered: bool  # 链上任何节点有规则命中
    levels: list[str]  # 链上触发的预警等级

    def to_dict(self) -> dict[str, Any]:
        return {
            "node": self.node.to_dict(),
            "path": [n.to_dict() for n in self.path],
            "path_confidence": round(self.path_confidence, 4) if self.path_confidence is not None else None,
            "triggered": self.triggered,
            "levels": self.levels,
        }


@dataclass
class PropagationReport:
    root: PropagationNode
    paths: list[PropagationPath]
    nodes_expanded: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "root": self.root.to_dict(),
            "paths": [p.to_dict() for p in self.paths],
            "nodes_expanded": self.nodes_expanded,
            "warnings": self.warnings,
        }


def propagate(
    db: Session,
    version_id: int,
    instance_id: int,
    *,
    max_depth: int = 4,
    include_kinds: tuple[str, ...] = ("causal_hypothesis", "dependency"),
    rule_top_levels: bool = True,
) -> PropagationReport:
    """从起始实例沿关系图做传导分析。

    include_kinds：参与传导的关系类型。默认只看因果假设与依赖——observed 关系
    （如"控股"）不是传导，混入会产生"控股 → 风险"这类伪路径。
    """
    if max_depth < 1 or max_depth > 8:
        raise svc.OntologyError("max_depth must be 1..8", status=400)
    root_inst = db.get(OntologyInstance, instance_id)
    if not root_inst or root_inst.version_id != version_id:
        raise svc.OntologyError("instance not found in this version", status=404)

    warnings: list[str] = []
    # 关系类型定义（relation 表）的 kind 优先；实例关系的 kind 作补充
    rel_kinds = {r.id: r.kind for r in db.query(Relation).filter(Relation.version_id == version_id).all()}

    def edge_kind(ir: InstanceRelation) -> str:
        return rel_kinds.get(ir.relation_id) or ir.kind

    nodes_by_id: dict[int, PropagationNode] = {}
    paths: list[PropagationPath] = []
    expanded = 0

    def evaluate(inst: OntologyInstance) -> list[dict[str, Any]]:
        """对该实例的属性应用整个规则集，返回命中的规则摘要。"""
        hits = svc.apply_rules_for_version(db, version_id, dict(inst.attributes or {}))
        return [
            {"code": h.code, "level": h.level, "message": h.message, "matched": h.matched, "missing_attrs": []}
            for h in hits
        ]

    def make_node(
        inst: OntologyInstance,
        depth: int,
        via_relation: str | None,
        via_kind: str | None,
        conf: float | None,
        via_evidence: dict[str, Any] | None = None,
    ) -> PropagationNode:
        ev = None
        if inst.evidence_id and inst.evidence:
            ev = svc._evidence(inst.evidence)
        return PropagationNode(
            instance_id=inst.id,
            name=inst.name,
            concept_slug=inst.concept.slug if inst.concept else "",
            depth=depth,
            via_relation=via_relation,
            via_kind=via_kind,
            confidence_edge=conf,
            rule_hits=evaluate(inst) if rule_top_levels else [],
            evidence=ev,
            via_evidence=via_evidence,
        )

    root = make_node(root_inst, 0, None, None, None)
    nodes_by_id[root_inst.id] = root

    # BFS：路径即从 root 到每个可达节点的唯一链（图可能带环，visited 防重入）
    queue: deque[tuple[OntologyInstance, list[PropagationNode], float | None]] = deque()
    queue.append((root_inst, [root], None))
    visited: set[int] = {root_inst.id}

    while queue:
        inst, chain, conf_so_far = queue.popleft()
        depth_exhausted = len(chain) - 1 >= max_depth
        out_relations = db.query(InstanceRelation).filter(InstanceRelation.source_id == inst.id).all()
        if depth_exhausted:
            # 深度用尽：仅检查回边记录传导环警告，不再扩展
            chain_ids = {n.instance_id for n in chain}
            for ir in out_relations:
                if edge_kind(ir) not in include_kinds:
                    continue
                tgt = db.get(OntologyInstance, ir.target_id)
                if tgt and tgt.id in chain_ids:
                    rel = db.get(Relation, ir.relation_id)
                    warnings.append(f"检测到传导环：{inst.name} → {tgt.name}，该分支停止扩展")
            continue
        for ir in out_relations:
            kind = edge_kind(ir)
            if kind not in include_kinds:
                continue
            tgt = db.get(OntologyInstance, ir.target_id)
            if not tgt or tgt.version_id != version_id:
                continue
            rel = db.get(Relation, ir.relation_id)
            edge_conf = ir.confidence if ir.confidence is not None else (rel.confidence if rel else None)
            new_conf = (conf_so_far * edge_conf) if (conf_so_far is not None and edge_conf is not None) else edge_conf
            edge_ev = svc._evidence(ir.evidence) if ir.evidence else None
            node = make_node(
                tgt, len(chain), rel.slug if rel else None, kind, edge_conf, via_evidence=edge_ev
            )
            node_chain = chain + [node]
            expanded += 1
            levels = sorted({h["level"] for n in node_chain for h in n.rule_hits})
            paths.append(
                PropagationPath(
                    node=node,
                    path=node_chain,
                    path_confidence=new_conf,
                    triggered=any(n.rule_hits for n in node_chain),
                    levels=levels,
                )
            )
            if tgt.id in {n.instance_id for n in chain}:
                # 路径内回边 = 传导环；记录警告，该分支不再扩展
                warnings.append(f"检测到传导环：{inst.name} → {tgt.name}，该分支停止扩展")
                continue
            visited.add(tgt.id)
            nodes_by_id.setdefault(tgt.id, node)
            if len(chain) <= max_depth:
                queue.append((tgt, node_chain, new_conf))

    # 排序：触发过的优先，其次按置信度降序
    paths.sort(key=lambda p: (not p.triggered, -(p.path_confidence or 0), -len(p.path)))
    unknown = {k for k in (ir.kind for ir in db.query(InstanceRelation).limit(50)) if k not in INSTANCE_RELATION_KINDS}
    if unknown:
        warnings.append(f"存在未识别的实例关系 kind：{sorted(unknown)}")
    return PropagationReport(root=root, paths=paths, nodes_expanded=expanded, warnings=warnings)
