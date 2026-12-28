"""规则引擎。纯函数、确定性，不走 LLM。

条件树节点：
    {attr, op, value}
    {all: [node, ...]} / {any: [node, ...]} / {not: node}
算子：> >= < <= == != in not_in between contains exists missing

设计要点：
- 事实缺失时条件为 False（不能把"没有数据"当成"没触发"），命中结果里会记录 missing_attrs，
  下游据此区分「未触发」与「无法判断」。
"""

from dataclasses import dataclass, field
from typing import Any

from app.ontology.constants import RULE_OPERATORS


class RuleError(ValueError):
    pass


@dataclass
class RuleHit:
    rule_id: int | None
    code: str
    name: str
    level: str
    action: str | None
    message: str | None
    priority: int
    then: dict = field(default_factory=dict)
    matched: list[str] = field(default_factory=list)  # 命中的条件描述
    facts_used: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "code": self.code,
            "name": self.name,
            "level": self.level,
            "action": self.action,
            "message": self.message,
            "priority": self.priority,
            "then": self.then,
            "matched": self.matched,
            "facts_used": self.facts_used,
        }


def _resolve(attr: str, facts: dict) -> tuple[bool, Any]:
    """支持 a.b.c 路径取值。返回 (是否存在, 值)。"""
    cur = facts
    for part in attr.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _compare(op: str, left: Any, value: Any) -> bool:
    try:
        if op == ">":
            return left > value
        if op == ">=":
            return left >= value
        if op == "<":
            return left < value
        if op == "<=":
            return left <= value
        if op == "==":
            return left == value
        if op == "!=":
            return left != value
        if op == "in":
            return left in value
        if op == "not_in":
            return left not in value
        if op == "between":
            lo, hi = value
            return lo <= left <= hi
        if op == "contains":
            if isinstance(left, str):
                return str(value) in left
            try:
                return value in left
            except TypeError:
                return False
    except TypeError:
        return False
    raise RuleError(f"unsupported operator: {op}")


def _desc(node: dict) -> str:
    if "attr" in node:
        return f"{node['attr']} {node.get('op')} {node.get('value')!r}"
    return "<group>"


def evaluate(node: dict, facts: dict, *, trace: list[str] | None = None) -> bool:
    """递归评估条件树。trace 收集命中的叶子条件。"""
    if not isinstance(node, dict):
        raise RuleError("condition node must be an object")

    if "all" in node:
        return all(evaluate(c, facts, trace=trace) for c in node["all"])
    if "any" in node:
        return any(evaluate(c, facts, trace=trace) for c in node["any"])
    if "not" in node:
        return not evaluate(node["not"], facts, trace=None)  # not 内部不记录 trace
    if "relates_to" in node:
        return _eval_relates_to(node["relates_to"], facts, trace)

    if "attr" not in node or "op" not in node:
        raise RuleError("condition node must have attr+op or all/any/not/relates_to")

    exists, value = _resolve(node["attr"], facts)
    op = node["op"]
    if op not in RULE_OPERATORS:
        raise RuleError(f"unsupported operator: {op}")

    if op == "exists":
        ok = exists
    elif op == "missing":
        ok = not exists
    else:
        if not exists:
            ok = False  # 数据缺失 → 无法判断 → 不命中
        else:
            ok = _compare(op, value, node.get("value"))

    if ok and trace is not None:
        trace.append(_desc(node))
    return ok


def _eval_relates_to(spec: dict, facts: dict, trace: list[str] | None) -> bool:
    """跨实例条件（V0.9.2）：对关系邻域里的每个关联实例求子条件。

    facts 的 __out__ / __in__ 注入邻域（服务层构造，见 apply_rules_for_instance）：
        {"__out__": {"guarantees": [对方实例 facts, ...]}}
        {"__in__":  {"risk_exposure_to": [对方实例 facts, ...]}}

    语义（与缺失≠触发一致）：
    - 邻域无该 relation（或为空列表）→ 不命中（没有关系不是违规，缺数据不误伤）
    - 任一关联实例满足 where → 命中（任一即可，刻画"存在这样的邻居"）
    - 关联实例缺属性 → 该邻居不命中，不影响其他邻居
    - spec 必须有 relation 和 as；as 作为子条件里的属性前缀（g.name 形式）
    """
    if not isinstance(spec, dict) or not spec.get("relation") or not spec.get("as"):
        raise RuleError("relates_to requires 'relation' and 'as'")
    direction = spec.get("direction", "out")
    if direction not in ("out", "in"):
        raise RuleError(f"relates_to direction must be out/in, got {direction!r}")
    where = spec.get("where")
    if not where:
        raise RuleError("relates_to requires 'where' sub-condition")

    prefix = spec["as"]
    neighborhood = facts.get(f"__{direction}__") or {}
    neighbors = neighborhood.get(spec["relation"]) or []
    for neighbor in neighbors:
        # 邻居属性以 as 为单层命名空间暴露：{"g": {邻居 facts}}——_resolve 的
        # 路径分割会正确解析 g.name 为 prefix 键下的嵌套取值
        scoped = {**facts, prefix: dict(neighbor or {})}
        if evaluate(where, scoped, trace=trace):
            return True
    return False


def _collect_missing(node: dict, facts: dict, out: set[str]) -> None:
    if "all" in node:
        for c in node["all"]:
            _collect_missing(c, facts, out)
    elif "any" in node:
        for c in node["any"]:
            _collect_missing(c, facts, out)
    elif "not" in node:
        _collect_missing(node["not"], facts, out)
    elif "attr" in node and node.get("op") not in ("exists", "missing"):
        exists, _ = _resolve(node["attr"], facts)
        if not exists:
            out.add(node["attr"])


def missing_attrs(node: dict, facts: dict) -> list[str]:
    out: set[str] = set()
    _collect_missing(node, facts, out)
    return sorted(out)


def in_scope(scope: dict, facts: dict) -> bool:
    """规则适用范围过滤。scope 里的每个键都必须与 facts 顶层值相等（列表则包含）。"""
    if not scope:
        return True
    for key, expected in scope.items():
        actual = facts.get(key)
        if isinstance(expected, list):
            if actual not in expected:
                return False
        elif actual != expected:
            return False
    return True


@dataclass
class RuleSpec:
    """apply_rules 的输入，与 ORM 解耦便于测试。"""

    rule_id: int | None
    code: str
    name: str
    when: dict
    then: dict
    scope: dict = field(default_factory=dict)
    priority: int = 100
    enabled: bool = True


def apply_rules(rules: list[RuleSpec], facts: dict) -> list[RuleHit]:
    """对 facts 应用规则集。返回按优先级排序的命中列表。"""
    hits: list[RuleHit] = []
    for r in rules:
        if not r.enabled or not in_scope(r.scope or {}, facts):
            continue
        trace: list[str] = []
        try:
            ok = evaluate(r.when, facts, trace=trace)
        except RuleError:
            continue
        if ok:
            then = r.then or {}
            used = {m.split(" ", 1)[0].split(".")[0] for m in trace} | set((r.scope or {}).keys())
            hits.append(
                RuleHit(
                    rule_id=r.rule_id,
                    code=r.code,
                    name=r.name,
                    level=then.get("level", "INFO"),
                    action=then.get("action"),
                    message=then.get("message"),
                    priority=r.priority,
                    then=then,
                    matched=trace,
                    facts_used={k: facts[k] for k in used if k in facts},
                )
            )
    level_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
    hits.sort(key=lambda h: (h.priority, level_order.get(h.level, 9)))
    return hits


def evaluate_single(rule: RuleSpec, facts: dict) -> dict:
    """单条规则评估，返回详细诊断（命中、命中的条件、缺失的数据）。"""
    try:
        trace: list[str] = []
        hit = evaluate(rule.when, facts, trace=trace)
        return {
            "code": rule.code,
            "hit": hit,
            "matched": trace,
            "missing_attrs": missing_attrs(rule.when, facts),
            "in_scope": in_scope(rule.scope or {}, facts),
            "then": (rule.then or {}) if hit else None,
        }
    except RuleError as e:
        return {"code": rule.code, "hit": False, "error": str(e)}
