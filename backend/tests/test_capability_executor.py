"""steps DSL 执行器测试：builtin / tool / llm / capability 四前缀 + 事件 + ADR-009 错误处理。"""


from app.agent.events import Emitter, InMemorySink
from app.capability import (
    CapabilityGraph,
    CapabilityNode,
    make_step_executor,
)


class FakeChatResult:
    def __init__(self, content: str) -> None:
        self.content = content

    def json(self):
        import json

        return json.loads(self.content)


class FakeGateway:
    """无密钥测试用：记录 prompt，返回固定内容。"""

    def __init__(self, content: str) -> None:
        self.content = content
        self.calls: list[dict] = []

    def chat(self, messages, **kw):
        self.calls.append({"messages": messages, **kw})
        return FakeChatResult(self.content)


class FakeTool:
    def __init__(self, name: str, value) -> None:
        self.name = name
        self.value = value

    def invoke(self, args):
        return self.value


class FakeRegistry:
    def __init__(self, tools: dict) -> None:
        self._tools = tools

    def find(self, name):
        return self._tools.get(name)


def _node(steps, output="out"):
    return CapabilityNode(
        name="ont.test", domain="ontology:test", inputs=(("a", "a"),), output=output, steps=tuple(steps)
    )


def _run_one(uses, with_args, input_data, gateway=None, registry=None):
    g = CapabilityGraph()
    node = _node([{"id": "s1", "uses": uses, "with": with_args}], output="out")
    g.register_node(node)
    gw = gateway or FakeGateway("{}")
    executor = make_step_executor(g, gw, tool_registry=registry)
    facts = dict(input_data)
    facts.setdefault("a", "E1")  # 节点声明输入端口 a；缺省占位，错误路径测试不依赖其值
    results, trace = g.run("out", facts, step_executor=executor)
    return results, trace, gw


def test_builtin_project():
    results, trace, _ = _run_one(
        "builtin.project",
        {"obj": "$input.a", "keys": ["k"]},
        {"a": {"k": "v", "junk": 1}},
    )
    assert results == [{"k": "v"}]
    assert trace == ["ont.test"]


def test_builtin_collect_and_refs():
    g = CapabilityGraph()
    node = _node(
        [
            {"id": "p", "uses": "builtin.project", "with": {"obj": "$input.a", "keys": ["k"]}},
            {"id": "c", "uses": "builtin.collect", "with": {"items": ["$steps.p", "literal"]}},
        ],
        output="out",
    )
    g.register_node(node)
    executor = make_step_executor(g, FakeGateway("{}"))
    results, _ = g.run("out", {"a": {"k": 42}}, step_executor=executor)
    assert results == [[{"k": 42}, "literal"]]


def test_builtin_unknown_raises_step_error():
    g = CapabilityGraph()
    node = _node([{"id": "s", "uses": "builtin.nope"}])
    g.register_node(node)
    executor = make_step_executor(g, FakeGateway("{}"))
    results, _ = g.run("out", {"a": 1}, step_executor=executor)
    # ADR-009：错误作为结果值，不中断
    assert "error" in results[0]


def test_tool_prefix():
    registry = FakeRegistry({"lookup": FakeTool("lookup", {"row": 7})})
    results, _, _ = _run_one("tool.lookup", {"eid": "$input.a"}, {"a": "E1"}, registry=registry)
    assert results == [{"row": 7}]


def test_tool_unknown_records_error():
    results, _, _ = _run_one("tool.missing", {}, {"a": 1})
    assert "error" in results[0]


def test_llm_prefix_uses_gateway():
    gw = FakeGateway('{"answer": 1}')
    results, _, seen = _run_one("llm.summarize", {"prompt": "$input.a"}, {"a": "hello"}, gateway=gw)
    assert results == ['{"answer": 1}']
    assert seen.calls[0]["task"] == "summarize"
    assert seen.calls[0]["messages"][0]["content"] == "hello"


def test_capability_prefix_recursion():
    inner = CapabilityNode(
        name="ont.inner",
        domain="ontology:inner",
        inputs=(("x", "x"),),
        output="doubled",
        steps=({"id": "p", "uses": "builtin.collect", "with": {"items": ["$input.x", "$input.x"]}},),
    )
    outer = CapabilityNode(
        name="ont.outer",
        domain="ontology:outer",
        inputs=(("n", "n"),),
        output="out",
        steps=({"id": "call", "uses": "capability.doubled", "with": {"x": "$input.n"}},),
    )
    g = CapabilityGraph()
    g.register_node(inner)
    g.register_node(outer)
    executor = make_step_executor(g, FakeGateway("{}"))
    results, _ = g.run("out", {"n": 5}, step_executor=executor)
    assert results == [[5, 5]]


def test_steps_emit_events():
    sink = InMemorySink()
    g = CapabilityGraph()
    node = _node([{"id": "s1", "uses": "builtin.project", "with": {"obj": "$input.a", "keys": []}}])
    g.register_node(node)
    executor = make_step_executor(g, FakeGateway("{}"), emitter=Emitter(run_id="r", sink=sink))
    g.run("out", {"a": {}}, step_executor=executor)
    types = [e.type for e in sink.events]
    assert "capability_step_start" in types
    assert "capability_step_end" in types


def test_dangling_step_ref_records_error():
    results, _, _ = _run_one("builtin.collect", {"items": ["$steps.late"]}, {"a": 1})
    assert "error" in results[0]
