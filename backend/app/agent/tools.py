"""工具定义与注册表。

参数 JSON Schema 从 type hints 自动生成（str→string, int→integer, float→number, bool→boolean,
list[T]→array, dict→object, X | None→nullable），docstring 首段进 description。
允许 parameters= 手写覆盖。

错误也是结果：handler 抛异常 → Runtime 捕获 → {"error": ...} 返回给模型，让模型决定重试或换路。
"""

from __future__ import annotations

import inspect
import json
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

_MISSING = inspect.Parameter.empty


class ToolError(RuntimeError):
    """工具执行失败。Runtime 会把它转成 {"error": ...} 喂回模型，不终止循环。"""


class UnknownTool(ToolError):
    pass


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema（function 级，不含 name/description）
    handler: Callable[..., Any]
    requires_approval: bool = False
    # 幂等：同参数重复调用返回缓存结果。默认 True；有副作用的工具（发邮件）设 False
    idempotent: bool = True
    tags: frozenset[str] = field(default_factory=frozenset)

    def schema(self) -> dict[str, Any]:
        """OpenAI function calling 格式。"""
        return {"name": self.name, "description": self.description, "parameters": self.parameters}

    def invoke(self, arguments: dict[str, Any]) -> Any:
        """校验必填参数后调用 handler。参数不匹配抛 ToolError。"""
        try:
            sig = inspect.signature(self.handler)
            sig.bind(**arguments)  # 只校验，不转换
        except TypeError as e:
            raise ToolError(f"invalid arguments for {self.name}: {e}") from e
        return self.handler(**arguments)


def tool(
    _fn: Callable | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    parameters: dict[str, Any] | None = None,
    requires_approval: bool = False,
    idempotent: bool = True,
    tags: list[str] | tuple[str, ...] = (),
) -> Tool | Callable[[Callable], Tool]:
    """装饰器或直接调用：@tool / @tool(name=..., requires_approval=True)。"""

    def wrap(fn: Callable) -> Tool:
        tname = name or fn.__name__
        tdesc = description or (inspect.getdoc(fn) or "").strip().split("\n\n")[0].strip()
        return Tool(
            name=tname,
            description=tdesc,
            parameters=parameters or schema_from_signature(fn),
            handler=fn,
            requires_approval=requires_approval,
            idempotent=idempotent,
            tags=frozenset(tags),
        )

    if _fn is not None:
        return wrap(_fn)
    return wrap


# ---------- schema 生成 ----------

_PY_TO_JSON = {str: "string", int: "integer", float: "number", bool: "boolean", dict: "object", Any: None}


def _resolve_annotation(ann: Any) -> tuple[str | None, bool, Any]:
    """返回 (json_type, nullable, item_type)。"""
    origin = typing.get_origin(ann)
    if origin is types.UnionType or origin is typing.Union:
        args = [a for a in typing.get_args(ann) if a is not type(None)]
        nullable = len(args) != len(typing.get_args(ann))
        jt, _, it = _resolve_annotation(args[0]) if args else (None, False, None)
        return jt, nullable, it
    if origin is list:
        (item,) = typing.get_args(ann) or (Any,)
        return "array", False, item
    if origin is dict:
        return "object", False, None
    jt = _PY_TO_JSON.get(ann)
    return jt, False, None


def schema_from_signature(fn: Callable) -> dict[str, Any]:
    """从函数签名生成 JSON Schema。不认识的类型退化为不声明 type（让模型自由发挥）。"""
    sig = inspect.signature(fn)
    doc = inspect.getdoc(fn) or ""
    param_docs: dict[str, str] = {}
    for line in doc.splitlines():
        line = line.strip()
        if line.startswith(":param ") or (line.startswith("- ") and ":" in line):
            body = line[len(":param ") :] if line.startswith(":param") else line[2:]
            pname, _, pdesc = body.partition(":")
            param_docs[pname.strip()] = pdesc.strip()

    props: dict[str, Any] = {}
    required: list[str] = []
    for pname, p in sig.parameters.items():
        if pname.startswith("_") or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            continue
        jt, nullable, item_t = (
            _resolve_annotation(p.annotation) if p.annotation is not _MISSING else (None, False, None)
        )
        prop: dict[str, Any] = {}
        if jt:
            prop["type"] = [jt, "null"] if nullable else jt
        if jt == "array":
            ijt, _, _ = _resolve_annotation(item_t)
            if ijt:
                prop["items"] = {"type": ijt}
        if pname in param_docs:
            prop["description"] = param_docs[pname]
        if p.default is not _MISSING and p.default is not None and isinstance(p.default, (str, int, float, bool)):
            prop["default"] = p.default
        props[pname] = prop
        if p.default is _MISSING:
            required.append(pname)

    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = required
    return out


# ---------- 注册表 ----------


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, t: Tool | Callable) -> Tool:
        if not isinstance(t, Tool):
            t = tool(t)
        if t.name in self._tools:
            raise ValueError(f"duplicate tool: {t.name}")
        self._tools[t.name] = t
        return t

    def get(self, name: str) -> Tool:
        try:
            return self._tools[name]
        except KeyError as e:
            raise UnknownTool(f"unknown tool: {name}. available: {sorted(self._tools)}") from e

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def find(self, name: str) -> Tool | None:
        """不抛错的 get。"""
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def schemas(self, *, only: list[str] | None = None, tags: set[str] | None = None) -> list[dict[str, Any]]:
        """给模型的工具列表。V0.5 Context Engine 会在这里按任务语义筛选子集。"""
        tools = [self._tools[n] for n in (only or self.names()) if n in self._tools]
        if tags:
            tools = [t for t in tools if t.tags & tags]
        return [t.schema() for t in tools]


def canonical_key(name: str, arguments: dict[str, Any]) -> str:
    """幂等键：工具名 + 排序后的参数 JSON。"""
    return f"{name}:{json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)}"
