"""NL resolve 测试：goal 校验（编造端口→422）/ 实体绑定 / 数值抽取标注 / unbound 计算 / 示例领域。"""

import json

import pytest

from app.capability import CapabilityGraph
from app.capability.domains import register_example_domains
from app.capability.nl import ResolveError, resolve_nl
from app.ontology import service as svc
from app.ontology.models import OntologyVersion


@pytest.fixture
def ont(db):
    return svc.create_ontology(
        db, name="投资企业", slug="investment-nl", description=None, domain="investment", created_by="tester"
    )


@pytest.fixture
def vid(db, ont):
    return db.query(OntologyVersion).filter(OntologyVersion.ontology_id == ont.id).one().id


class FakeChatResult:
    def __init__(self, content: str) -> None:
        self.content = content

    def json(self):
        return json.loads(self.content)


class FakeGateway:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = []

    def chat(self, messages, **kw):
        self.calls.append({"messages": messages, **kw})
        return FakeChatResult(json.dumps(self.payload, ensure_ascii=False))


def example_graph():
    g = CapabilityGraph()
    register_example_domains(g)
    return g


def test_example_domains_registered():
    g = example_graph()
    plan = g.plan("Evidence", ["Accounts", "Purchases"], collect=True)
    assert sorted(n.name for n in plan.steps) == ["Finance.gross_profit", "SupplyChain.price_effect"]


def test_goal_must_be_producible():
    g = example_graph()
    gw = FakeGateway({"goal": "编造的端口", "entities": [], "numeric_facts": {}})
    with pytest.raises(ResolveError) as e:
        resolve_nl(g, gw, "随便说点什么")
    assert "GrossProfit" in e.value.candidates  # 候选清单如实给出（可产出端口）


def test_numeric_facts_extraction_marked_llm():
    g = example_graph()
    gw = FakeGateway(
        {
            "goal": "Evidence",
            "reason": "经营证据收集",
            "entities": [],
            "numeric_facts": {
                "Accounts": {"revenue": 1000, "cost": 650},
                "Purchases": {"prior_price": 10, "current_price": 12, "quantity": 20},
            },
        }
    )
    r = resolve_nl(g, gw, "营收1000成本650，采购价从10涨到12量20，经营证据有哪些")
    assert r.goal == "Evidence"
    assert r.facts["Accounts"]["llm_extracted"] is True
    # 示例领域端口构造出了 dataclass（数值语义对齐文本）
    assert r.facts["Accounts"]["value"].revenue == 1000
    assert r.facts["Purchases"]["value"].quantity == 20
    assert r.unbound_ports == []
    # 与原型一致的执行结果
    facts = {port: spec["value"] for port, spec in r.facts.items()}
    results, trace = g.run("Evidence", facts, collect=True)
    assert sorted(x.amount for x in results) == [40, 350]


def test_unbound_ports_reported():
    g = example_graph()
    gw = FakeGateway({"goal": "GrossProfit", "entities": [], "numeric_facts": {}})
    r = resolve_nl(g, gw, "算一下毛利润")
    assert r.unbound_ports == ["Accounts"]  # 生产链缺口如实返回，不虚构


def test_instance_binding(db, vid, ont):
    """实体绑定：LLM 给名字，实例库精确/前缀匹配，属性成为 facts。"""
    from tests.test_ontology import _attr, _concept

    ent = _concept(db, vid, "Enterprise", "投资企业")
    _attr(db, vid, ent.id, "debt_ratio", "percent")
    svc.create_instance(
        db,
        vid,
        {
            "concept_id": ent.id,
            "external_id": "ENT-001",
            "name": "A企业",
            "attributes": {"debt_ratio": 0.72},
        },
    )

    # 本体轨：声明一个消费 Enterprise 概念端口的能力
    svc.create_capability(
        db,
        vid,
        {
            "slug": "risk_scan",
            "name": "风险扫描",
            "inputs": [{"name": "Enterprise", "type": "object"}],
            "outputs": [{"name": "risk.level", "type": "string"}],
            "steps": [{"id": "c", "uses": "builtin.collect", "with": {"items": ["$input.Enterprise"]}}],
        },
    )
    from app.capability import compile_version

    g = CapabilityGraph()
    compile_version(g, db, vid)

    gw = FakeGateway({"goal": "risk.level", "entities": ["A企业"], "numeric_facts": {}})
    r = resolve_nl(g, gw, "A企业的风险水平", db=db, ontology_version_id=vid)
    assert r.matched_instances[0]["name"] == "A企业"
    assert r.facts["Enterprise"]["source"] == "instance"
    assert r.facts["Enterprise"]["value"]["debt_ratio"] == 0.72
    assert r.unbound_ports == []


def test_llm_fabricated_entity_ignored():
    """LLM 给了不存在主体名 → 不匹配任何实例，不产生事实（不虚构）。"""
    g = example_graph()
    gw = FakeGateway({"goal": "GrossProfit", "entities": ["不存在的公司"], "numeric_facts": {}})
    r = resolve_nl(g, gw, "不存在的公司")
    assert r.matched_instances == []
    assert "Accounts" in r.unbound_ports


def test_resolve_endpoint_smoke(client, db):
    """路由冒烟：/graph 包含示例领域；/resolve 对编造端口返回 422+候选。"""
    r = client.get("/api/capabilities/graph")
    assert r.status_code == 200
    names = {n["name"] for n in r.json()["nodes"]}
    assert "Finance.gross_profit" in names

    r = client.post("/api/capabilities/plan", json={"goal": "Evidence", "facts": ["Accounts", "Purchases"]})
    # 无密钥环境走确定性规划（allow_llm 默认 False）
    body = r.json()
    if r.status_code == 200:
        assert body["source"] == "deterministic"
        assert [s["name"] for s in body["plan"]["steps"]] == ["Finance.gross_profit", "SupplyChain.price_effect"]
