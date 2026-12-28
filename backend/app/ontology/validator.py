"""本体校验器。

两层：
1. 结构校验 validate_version()：针对一个 draft 版本的元模型本身（slug 唯一、引用不悬空、JSON 可解析）。
   发布前必须通过。
2. 约束校验 validate_instance()：SHACL 思路，用 Constraint 校验实例属性。编辑实例时即时调用。

纯函数、不触网、不依赖 LLM。输出统一的 Issue 列表，前端直接高亮。
"""

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.ontology.models import (
    ATTRIBUTE_DATATYPES,
    CONCEPT_KINDS,
    RELATION_KINDS,
    RULE_OPERATORS,
    Attribute,
    Capability,
    Concept,
    Constraint,
    OntologyInstance,
    Relation,
    Rule,
    SemanticTerm,
)

VALID_USES_PREFIXES = ("builtin.", "tool.", "capability.", "llm.")


@dataclass
class Issue:
    code: str
    message: str
    path: str = ""  # 如 concepts.Enterprise / rules.FINANCIAL_RISK_001.when
    severity: str = "error"


@dataclass
class ValidationResult:
    issues: list[Issue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "issues": [
                {"code": i.code, "message": i.message, "path": i.path, "severity": i.severity} for i in self.issues
            ],
        }


# ---------- 条件树（规则 when）----------


def validate_condition_tree(node, path: str, issues: list[Issue]) -> bool:
    """递归校验 when 条件树。返回是否合法。"""
    if not isinstance(node, dict):
        issues.append(Issue("rule.when_not_object", "条件节点必须是对象", path))
        return False
    if "all" in node or "any" in node:
        key = "all" if "all" in node else "any"
        children = node[key]
        if not isinstance(children, list) or not children:
            issues.append(Issue("rule.when_empty_group", f"{key} 至少需要一个子条件", path))
            return False
        return all(validate_condition_tree(c, f"{path}.{key}[{i}]", issues) for i, c in enumerate(children))
    if "not" in node:
        return validate_condition_tree(node["not"], f"{path}.not", issues)
    if "relates_to" in node:
        spec = node["relates_to"]
        if not isinstance(spec, dict):
            issues.append(Issue("rule.relates_to_not_object", "relates_to 必须是对象", path))
            return False
        if not spec.get("relation") or not isinstance(spec.get("relation"), str):
            issues.append(Issue("rule.relates_to_missing_relation", "relates_to 需要 relation（关系类型 slug）", path))
            return False
        if not spec.get("as") or not isinstance(spec.get("as"), str):
            issues.append(Issue("rule.relates_to_missing_alias", "relates_to 需要 as（邻居属性前缀）", path))
            return False
        if spec.get("direction") not in (None, "out", "in"):
            issues.append(Issue("rule.relates_to_bad_direction", "relates_to direction 只能是 out/in", path))
            return False
        where = spec.get("where")
        if not where:
            issues.append(Issue("rule.relates_to_missing_where", "relates_to 需要 where 子条件", path))
            return False
        else:
            return validate_condition_tree(where, f"{path}.relates_to.where", issues)
    if "attr" in node and "op" in node:
        if node["op"] not in RULE_OPERATORS:
            issues.append(Issue("rule.bad_operator", f"不支持的算子 {node['op']!r}", path))
            return False
        if node["op"] == "between" and not (isinstance(node.get("value"), list) and len(node["value"]) == 2):
            issues.append(Issue("rule.bad_between", "between 需要 [min, max] 两元素数组", path))
            return False
        return True
    issues.append(
        Issue(
            "rule.when_malformed",
            "条件节点需为 {attr, op, value} / {all|any: [...]} / {not: {...}} / {relates_to: {...}}",
            path,
        )
    )
    return False


# ---------- 结构校验 ----------


def validate_version(db: Session, version_id: int) -> ValidationResult:
    """校验一个版本内的元模型结构。发布前调用。"""
    res = ValidationResult()
    issues = res.issues

    concepts = db.query(Concept).filter(Concept.version_id == version_id).all()
    c_by_slug = {c.slug: c for c in concepts}

    for c in concepts:
        if c.kind not in CONCEPT_KINDS:
            issues.append(Issue("concept.bad_kind", f"未知概念类型 {c.kind!r}", f"concepts.{c.slug}"))
        if c.parent_id:
            parent = db.get(Concept, c.parent_id)
            if not parent or parent.version_id != version_id:
                issues.append(Issue("concept.bad_parent", "父概念不存在或不属于本版本", f"concepts.{c.slug}"))
            elif parent.id == c.id:
                issues.append(Issue("concept.self_parent", "概念不能继承自己", f"concepts.{c.slug}"))
            else:
                # 继承环检测
                seen, cur = {c.id}, parent
                while cur and cur.parent_id:
                    if cur.parent_id in seen:
                        issues.append(Issue("concept.inheritance_cycle", "概念继承形成环", f"concepts.{c.slug}"))
                        break
                    seen.add(cur.parent_id)
                    cur = db.get(Concept, cur.parent_id)

    attrs = db.query(Attribute).filter(Attribute.version_id == version_id).all()
    for a in attrs:
        p = f"concepts.{c_by_slug[a.concept.slug].slug if a.concept else a.concept_id}.attributes.{a.slug}"
        if a.datatype not in ATTRIBUTE_DATATYPES:
            issues.append(Issue("attribute.bad_datatype", f"未知数据类型 {a.datatype!r}", p))
        if a.datatype == "enum" and not a.enum_values:
            issues.append(Issue("attribute.enum_without_values", "enum 类型必须提供 enum_values", p))

    relations = db.query(Relation).filter(Relation.version_id == version_id).all()
    for r in relations:
        p = f"relations.{r.slug}"
        if r.kind not in RELATION_KINDS:
            issues.append(Issue("relation.bad_kind", f"未知关系类型 {r.kind!r}", p))
        if not r.domain_id or r.domain_id not in {c.id for c in concepts}:
            issues.append(Issue("relation.bad_domain", "关系的 domain 必须指向本版本的概念", p))
        if not r.range_id or r.range_id not in {c.id for c in concepts}:
            issues.append(Issue("relation.bad_range", "关系的 range 必须指向本版本的概念", p))
        if r.kind == "causal_hypothesis" and (r.confidence is None or not 0 <= r.confidence <= 1):
            issues.append(Issue("relation.hypothesis_needs_confidence", "传导假设必须标注 0~1 的 confidence", p))
        if r.min_cardinality < 0 or (r.max_cardinality is not None and r.max_cardinality < r.min_cardinality):
            issues.append(Issue("relation.bad_cardinality", "基数非法：min < 0 或 max < min", p))

    for t in db.query(SemanticTerm).filter(SemanticTerm.version_id == version_id).all():
        if not t.concept_id or t.concept_id not in {c.id for c in concepts}:
            issues.append(Issue("term.bad_concept", "术语必须指向本版本的概念", f"terms.{t.term}"))

    for cn in db.query(Constraint).filter(Constraint.version_id == version_id).all():
        p = f"constraints.{cn.slug}"
        if cn.type not in ("required", "datatype", "range", "cardinality", "integrity"):
            issues.append(Issue("constraint.bad_type", f"未知约束类型 {cn.type!r}", p))
        if not cn.concept_id or cn.concept_id not in {c.id for c in concepts}:
            issues.append(Issue("constraint.bad_concept", "约束必须指向本版本的概念", p))

    rules = db.query(Rule).filter(Rule.version_id == version_id).all()
    for r in rules:
        p = f"rules.{r.code}"
        validate_condition_tree(r.when, f"{p}.when", issues)

    caps = db.query(Capability).filter(Capability.version_id == version_id).all()
    rule_slugs = {r.slug for r in rules}
    for cap in caps:
        p = f"capabilities.{cap.slug}"
        if not cap.steps:
            issues.append(Issue("capability.no_steps", "能力至少需要一个步骤", p))
            continue
        step_ids: set[str] = set()
        for i, step in enumerate(cap.steps):
            sp = f"{p}.steps[{i}]"
            if not isinstance(step, dict):
                issues.append(Issue("capability.step_not_object", "步骤必须是对象", sp))
                continue
            sid = step.get("id")
            if not sid:
                issues.append(Issue("capability.step_no_id", "步骤缺少 id", sp))
            elif sid in step_ids:
                issues.append(Issue("capability.duplicate_step_id", f"步骤 id 重复：{sid}", sp))
            else:
                step_ids.add(sid)
            uses = step.get("uses", "")
            if not isinstance(uses, str) or not uses.startswith(VALID_USES_PREFIXES):
                issues.append(
                    Issue("capability.bad_uses", f"uses 必须以 builtin./tool./capability./llm. 开头：{uses!r}", sp)
                )
        # $steps.x 引用必须存在且在之前定义（天然无环）
        defined: set[str] = set()
        for i, step in enumerate(cap.steps):
            if not isinstance(step, dict):
                continue
            refs = _collect_refs(step.get("with", {}))
            for ref in refs:
                if ref.startswith("$steps."):
                    target = ref[len("$steps.") :]
                    if target not in defined:
                        issues.append(
                            Issue("capability.dangling_ref", f"引用了未定义或靠后的步骤 {ref!r}", f"{p}.steps[{i}]")
                        )
            if step.get("id"):
                defined.add(step["id"])
        for rs in cap.depends_on_rules or []:
            if rs not in rule_slugs:
                issues.append(Issue("capability.dangling_rule", f"依赖的规则不存在：{rs}", p))
        for cs in cap.depends_on_concepts or []:
            if cs not in c_by_slug:
                issues.append(Issue("capability.dangling_concept", f"依赖的概念不存在：{cs}", p))
        if cap.slug in _collect_capability_refs(cap):
            issues.append(Issue("capability.self_reference", "能力不能调用自己", p))

    return res


def _collect_refs(obj) -> set[str]:
    """递归收集 with 里所有 $input.x / $steps.x 字符串引用。"""
    found: set[str] = set()
    if isinstance(obj, str) and obj.startswith("$"):
        found.add(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            found |= _collect_refs(v)
    elif isinstance(obj, list):
        for v in obj:
            found |= _collect_refs(v)
    return found


def _collect_capability_refs(cap: Capability) -> set[str]:
    """收集能力步骤里 `uses: capability.xxx` 引用的其他能力 slug。"""
    refs: set[str] = set()
    for step in cap.steps or []:
        if isinstance(step, dict):
            uses = step.get("uses", "")
            if uses.startswith("capability."):
                refs.add(uses[len("capability.") :])
    return refs


# ---------- 实例约束校验（SHACL 思路） ----------

_PY_TYPES = {
    "string": str,
    "boolean": bool,
    "text": str,
    "number": (int, float),
    "money": (int, float),
    "percent": (int, float),
}


def _check_datatype(value, datatype: str, enum_values) -> str | None:
    """返回错误信息或 None。"""
    if datatype == "enum":
        return None if enum_values and value in enum_values else f"值必须是 {enum_values} 之一"
    if datatype in ("date", "datetime"):
        if isinstance(value, str):
            return None  # ISO 字符串即可，具体格式由前端/ETL 保证
        return "日期必须是 ISO 字符串"
    py_t = _PY_TYPES.get(datatype)
    if py_t is None:
        return f"未知数据类型 {datatype}"
    if isinstance(value, bool) and datatype != "boolean":
        return "布尔值不能用于非 boolean 类型"
    if not isinstance(value, py_t):
        return f"期望 {datatype}，实际 {type(value).__name__}"
    return None


def validate_instance(db: Session, instance: OntologyInstance) -> ValidationResult:
    """用 Concept 上的 Attribute 定义与 Constraint 校验实例属性。"""
    res = ValidationResult()
    concept = db.get(Concept, instance.concept_id)
    if not concept:
        res.issues.append(Issue("instance.no_concept", "实例所属概念不存在", "instance.concept_id"))
        return res

    attrs = {a.slug: a for a in db.query(Attribute).filter(Attribute.concept_id == concept.id).all()}
    data = instance.attributes or {}

    for slug, attr in attrs.items():
        if attr.required and slug not in data:
            res.issues.append(Issue("attribute.required", f"必填属性缺失：{attr.name}", f"attributes.{slug}"))
        if slug in data:
            err = _check_datatype(data[slug], attr.datatype, attr.enum_values)
            if err:
                res.issues.append(Issue("attribute.datatype", f"{attr.name}：{err}", f"attributes.{slug}"))
            elif attr.datatype in ("number", "money", "percent") and data[slug] is not None:
                v = data[slug]
                if attr.min_value is not None and v < attr.min_value:
                    res.issues.append(
                        Issue("attribute.below_min", f"{attr.name} 不能小于 {attr.min_value}", f"attributes.{slug}")
                    )
                if attr.max_value is not None and v > attr.max_value:
                    res.issues.append(
                        Issue("attribute.above_max", f"{attr.name} 不能大于 {attr.max_value}", f"attributes.{slug}")
                    )

    for c in db.query(Constraint).filter(Constraint.concept_id == concept.id, Constraint.enabled.is_(True)).all():
        spec = c.spec or {}
        if c.type == "required":
            for slug in spec.get("attributes", []):
                if slug not in data:
                    res.issues.append(
                        Issue("constraint.required", f"{c.name}：缺少 {slug}", f"attributes.{slug}", c.severity)
                    )
        elif c.type == "datatype":
            for slug, dt in spec.get("attributes", {}).items():
                if slug in data:
                    err = _check_datatype(data[slug], dt, None)
                    if err:
                        res.issues.append(
                            Issue("constraint.datatype", f"{c.name}：{slug} {err}", f"attributes.{slug}", c.severity)
                        )
        elif c.type == "range":
            for slug, rng in spec.get("attributes", {}).items():
                if slug in data and isinstance(data[slug], (int, float)) and not isinstance(data[slug], bool):
                    lo, hi = rng.get("min"), rng.get("max")
                    v = data[slug]
                    if (lo is not None and v < lo) or (hi is not None and v > hi):
                        res.issues.append(
                            Issue(
                                "constraint.range",
                                f"{c.name}：{slug}={v} 不在 [{lo}, {hi}]",
                                f"attributes.{slug}",
                                c.severity,
                            )
                        )
        elif c.type == "integrity":
            expr = spec.get("expression")
            if isinstance(expr, str) and expr:
                ok, err = _safe_eval(expr, data)
                if not ok:
                    res.issues.append(
                        Issue(
                            "constraint.integrity", f"{c.name}：{err or '完整性约束不满足'}", "attributes", c.severity
                        )
                    )
        # cardinality 针对 InstanceRelation，在关系写入时校验（见 service.create_instance_relation）
    return res


_ALLOWED_NODES = (
    "Expression",
    "BoolOp",
    "And",
    "Or",
    "Not",
    "Compare",
    "Lt",
    "LtE",
    "Gt",
    "GtE",
    "Eq",
    "NotEq",
    "BinOp",
    "Add",
    "Sub",
    "Mult",
    "Div",
    "UnaryOp",
    "USub",
    "Constant",
    "Name",
    "Load",
)


def _safe_eval(expr: str, data: dict) -> tuple[bool, str | None]:
    """安全求值 integrity 表达式：只允许比较/算术/布尔运算与属性名。不调用任何函数。"""
    import ast

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        return False, f"表达式语法错误：{e.msg}"
    for node in ast.walk(tree):
        if type(node).__name__ not in _ALLOWED_NODES:
            return False, f"表达式不允许使用 {type(node).__name__}"
    try:
        return bool(eval(compile(tree, "<constraint>", "eval"), {"__builtins__": {}}, dict(data))), None  # noqa: S307
    except Exception as e:  # 属性缺失/类型不匹配
        return False, f"表达式无法求值：{e}"
