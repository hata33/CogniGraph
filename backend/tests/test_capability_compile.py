"""双轨编译器测试：代码轨（Python 签名）+ 本体轨（Capability 表）。"""

from dataclasses import dataclass

import pytest

from app.capability import CapabilityGraph, compile_function, compile_version
from app.capability.compile_py import register_into
from app.ontology import service as svc
from app.ontology.models import OntologyVersion


@pytest.fixture
def ont(db):
    return svc.create_ontology(
        db, name="能力测试", slug="capability-test", description=None, domain=None, created_by="tester"
    )


@pytest.fixture
def vid(db, ont):
    return db.query(OntologyVersion).filter(OntologyVersion.ontology_id == ont.id).one().id


@dataclass(frozen=True)
class Invoice:
    total: int


@dataclass(frozen=True)
class TaxedAmount:
    total: int


def tax(invoice: Invoice) -> TaxedAmount:
    return TaxedAmount(invoice.total * 2)


# ---- 代码轨 ----


def test_compile_signature():
    compiled = compile_function(tax, "Billing")
    assert compiled.node.name == "Billing.tax"
    assert compiled.node.inputs == (("invoice", "Invoice"),)
    assert compiled.node.output == "TaxedAmount"
    assert compiled.node.output_type is TaxedAmount
    # __mro__：TaxedAmount 无自定义父类（object 截断），Invoice 同
    assert all(parent != "object" for _, parent in compiled.hierarchy)


def test_compile_inheritance_from_mro():
    @dataclass(frozen=True)
    class Base:
        v: int

    @dataclass(frozen=True)
    class Child(Base):
        pass

    def make() -> Child:
        return Child(1)

    compiled = compile_function(make, "M")
    assert (("Child", "Base")) in compiled.hierarchy


def test_compile_rejects_bad_signatures():
    def no_return():
        return 1

    def varargs(*args: int) -> int:
        return 1

    def untyped(x) -> int:
        return 1

    for fn in (no_return, varargs, untyped):
        with pytest.raises(TypeError):
            compile_function(fn, "Bad")


def test_register_into_builds_graph():
    g = CapabilityGraph()
    nodes = register_into(g, "Billing", tax)
    assert [n.name for n in nodes] == ["Billing.tax"]
    assert g.producer_of("TaxedAmount").name == "Billing.tax"
    with pytest.raises(ValueError):
        register_into(g, "Billing", tax)  # 重名


# ---- 本体轨（conftest db fixture） ----


def _make_capability(db, vid, slug="solvency"):
    return svc.create_capability(
        db,
        vid,
        {
            "slug": slug,
            "name": slug,
            "inputs": [{"name": "enterprise.profile", "type": "object"}],
            "outputs": [{"name": "risk.level", "type": "string"}],
            "steps": [
                {
                    "id": "calc",
                    "uses": "builtin.project",
                    "with": {"obj": "$input.enterprise.profile", "keys": ["debt_ratio"]},
                }
            ],
            "depends_on_concepts": [],
        },
    )


def test_compile_capability_row(db, vid):
    _make_capability(db, vid)
    rows = svc.capabilities_for_version(db, vid)
    from app.capability.compile_ontology import compile_capability_row

    n = compile_capability_row(rows[0])
    assert n.name == "ontology.solvency"
    assert n.inputs == (("enterprise.profile", "enterprise.profile"),)
    assert n.output == "risk.level"
    assert n.steps and n.steps[0]["uses"] == "builtin.project"


def test_compile_version_into_graph(db, vid):
    _make_capability(db, vid)
    g = CapabilityGraph()
    nodes = compile_version(g, db, vid)
    assert [n.name for n in nodes] == ["ontology.solvency"]
    assert g.producer_of("risk.level") is not None
    plan = g.plan("risk.level", ["enterprise.profile"])
    assert [s.name for s in plan.steps] == ["ontology.solvency"]


def test_compile_requires_steps(db, vid):
    svc.create_capability(
        db,
        vid,
        {"slug": "nostep", "name": "n", "inputs": [], "outputs": [], "steps": []},
    )
    rows = svc.capabilities_for_version(db, vid)
    from app.capability.compile_ontology import compile_capability_row

    with pytest.raises(ValueError):
        compile_capability_row(rows[0])
