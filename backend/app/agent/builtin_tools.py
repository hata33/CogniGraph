"""内置工具：把 Ontology 规则引擎、本体查询、计算器暴露给 Agent。

这是 Ontology Engine → Agent 的第一个连接点。工具本身不依赖 DB session 在闭包里，
而是通过 `bind(db)` 工厂在请求时构造，避免 session 跨请求泄漏。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.agent.tools import Tool, ToolRegistry, tool
from app.ontology import service as svc

# ---------- 无状态工具 ----------


@tool(name="calculator", description="四则运算。只允许数字、括号、+ - * / 和 **。", tags=["math"])
def calculator(expression: str) -> dict[str, Any]:
    """计算表达式。

    :param expression: Python 算术表达式，如 "(8000 - 6000) / 6000 * 100"
    """
    import ast
    import operator

    allowed = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
    }
    tree = ast.parse(expression, mode="eval")

    for n in ast.walk(tree):
        if isinstance(n, (ast.BinOp, ast.UnaryOp)):
            if type(n.op) not in allowed:
                raise ValueError(f"unsupported operator: {type(n.op).__name__}")
        elif type(n) in allowed:  # op 节点本身（ast.Add 等）会被 walk 到，放行
            continue
        elif not isinstance(n, (ast.Expression, ast.Constant, ast.Load)):
            raise ValueError("unsupported syntax")
        elif isinstance(n, ast.Constant) and not isinstance(n.value, (int, float)):
            raise ValueError("only numeric constants allowed")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in allowed:
            return allowed[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in allowed:
            return allowed[type(node.op)](ev(node.operand))
        raise ValueError("unsupported syntax")

    return {"expression": expression, "value": ev(tree)}


# ---------- 需要数据库的工具（工厂） ----------


def make_ontology_tools(db: Session, version_id: int | None = None) -> list[Tool]:
    """构造绑定到某个 DB session 的本体工具。version_id 为 None 时用 ontology 的 published 最新版本。"""

    def _resolve_version() -> int:
        if version_id is not None:
            return version_id
        from app.ontology.models import VERSION_PUBLISHED, OntologyVersion

        v = (
            db.query(OntologyVersion)
            .filter(OntologyVersion.status == VERSION_PUBLISHED)
            .order_by(OntologyVersion.published_at.desc())
            .first()
        )
        if not v:
            raise ValueError("no published ontology version; set version_id explicitly")
        return v.id

    def _published_versions() -> list[dict[str, Any]]:
        from app.ontology.models import VERSION_PUBLISHED, OntologyVersion

        rows = (
            db.query(OntologyVersion)
            .filter(OntologyVersion.status == VERSION_PUBLISHED)
            .order_by(OntologyVersion.published_at.desc())
            .all()
        )
        return [
            {
                "version_id": r.id,
                "ontology_id": r.ontology_id,
                "label": r.version_label,
                "published_at": r.published_at.isoformat() if r.published_at else None,
            }
            for r in rows
        ]

    @tool(
        name="list_ontology_versions",
        description="列出已发布的本体版本。先调它拿到 version_id，再用其他本体工具。",
        tags=["ontology"],
    )
    def list_ontology_versions() -> dict[str, Any]:
        return {"versions": _published_versions()}

    @tool(
        name="search_concepts",
        description="按名称或 slug 模糊搜索本体概念，返回属性定义和别名术语。",
        tags=["ontology"],
    )
    def search_concepts(query: str, version_id: int | None = None) -> dict[str, Any]:
        """搜索概念。

        :param query: 关键词，匹配 name / slug / 术语
        :param version_id: 本体版本；不传则用最新发布版
        """
        from app.ontology.models import Concept, SemanticTerm

        vid = version_id or _resolve_version()
        like = f"%{query}%"
        rows = (
            db.query(Concept)
            .filter(Concept.version_id == vid, (Concept.name.like(like)) | (Concept.slug.like(like)))
            .all()
        )
        term_hits = (
            db.query(SemanticTerm.concept_id)
            .filter(SemanticTerm.version_id == vid, SemanticTerm.term.like(like))
            .distinct()
            .all()
        )
        ids = {c.id for c in rows} | {t[0] for t in term_hits}
        concepts = db.query(Concept).filter(Concept.id.in_(ids)).all() if ids else []
        return {"version_id": vid, "concepts": [svc.concept_to_dict(c) for c in concepts]}

    @tool(name="get_rules", description="列出本体里的业务规则（code、条件、适用范围）。", tags=["ontology", "rules"])
    def get_rules(version_id: int | None = None) -> dict[str, Any]:
        from app.ontology.models import Rule

        vid = version_id or _resolve_version()
        rules = db.query(Rule).filter(Rule.version_id == vid).all()
        return {"version_id": vid, "rules": [svc.rule_to_dict(r) for r in rules]}

    @tool(
        name="apply_rules",
        description="对一组事实（如企业财务指标）应用本体规则集，返回命中的规则、等级和命中的条件。",
        tags=["ontology", "rules"],
    )
    def apply_rules(
        facts: dict[str, Any], version_id: int | None = None, codes: list[str] | None = None
    ) -> dict[str, Any]:
        """应用规则。

        :param facts: 事实字典，键为属性名，如 {"debt_ratio": 0.78}
        :param version_id: 本体版本；不传则用最新发布版
        :param codes: 只应用这些规则 code；不传则全部
        """
        vid = version_id or _resolve_version()
        hits = svc.apply_rules_for_version(db, vid, facts, codes=codes)
        return {"version_id": vid, "hits": [h.to_dict() for h in hits], "count": len(hits)}

    @tool(
        name="validate_facts",
        description="用本体的概念约束校验一组事实是否合法（类型、范围、必填）。返回 violations 列表。",
        tags=["ontology"],
    )
    def validate_facts(concept_slug: str, facts: dict[str, Any], version_id: int | None = None) -> dict[str, Any]:
        from app.ontology.models import Concept, OntologyInstance
        from app.ontology.validator import validate_instance

        vid = version_id or _resolve_version()
        c = db.query(Concept).filter(Concept.version_id == vid, Concept.slug == concept_slug).first()
        if not c:
            return {"error": f"concept '{concept_slug}' not found in version {vid}"}
        inst = OntologyInstance(concept_id=c.id, name="_validate", attributes=facts)
        res = validate_instance(db, inst)
        return {"ok": res.ok, "violations": [i.__dict__ for i in res.issues]}

    @tool(
        name="query_instances",
        description="查询本体里的实例（事实）。可按概念 slug 过滤。返回属性与有效时间。",
        tags=["ontology"],
    )
    def query_instances(
        concept_slug: str | None = None, version_id: int | None = None, limit: int = 20
    ) -> dict[str, Any]:
        from app.ontology.models import OntologyInstance

        vid = version_id or _resolve_version()
        q = db.query(OntologyInstance).filter(OntologyInstance.version_id == vid)
        if concept_slug:
            from app.ontology.models import Concept

            c = db.query(Concept).filter(Concept.version_id == vid, Concept.slug == concept_slug).first()
            if not c:
                return {"error": f"concept '{concept_slug}' not found"}
            q = q.filter(OntologyInstance.concept_id == c.id)
        rows = q.limit(min(limit, 100)).all()
        return {"version_id": vid, "instances": [svc.instance_to_dict(i) for i in rows]}

    return [list_ontology_versions, search_concepts, get_rules, apply_rules, validate_facts, query_instances]


def default_registry(db: Session | None = None, version_id: int | None = None) -> ToolRegistry:
    """默认工具集：计算器 + （有 DB 时）本体工具 + 知识检索工具。"""
    reg = ToolRegistry()
    reg.register(calculator)
    if db is not None:
        for t in make_ontology_tools(db, version_id):
            reg.register(t)
        from app.rag.service import make_rag_tools

        for t in make_rag_tools(db):
            reg.register(t)
        from app.agent.memory import make_memory_tools

        for t in make_memory_tools(db):
            reg.register(t)
        # Multi-Agent：委派工具（需要 gateway；测试环境由调用方注入）
        try:
            from app.agent.multi_agent import make_subagent_tools
            from app.api.routes.llm import get_gateway as _gw

            for t in make_subagent_tools(db, _gw(), reg):
                reg.register(t)
        except Exception:  # noqa: BLE001 — 委派是可选能力
            pass
    return reg
