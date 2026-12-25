"""本体 AI 自动抽取：候选生成、Evidence 挂载、非法候选跳过、无模型报错。"""

import json

import pytest

from app.documents.service import ingest
from app.llm.router import NoModelAvailable
from app.ontology import service as svc
from app.ontology.extractor import extract_from_document
from app.ontology.models import OntologyVersion
from tests.test_agent_runtime import FakeGateway

EXTRACT = {
    "concepts": [
        {
            "slug": "Enterprise",
            "name": "投资企业",
            "kind": "entity",
            "description": "集团投资的标的企业",
            "attributes": [
                {"slug": "debt_ratio", "name": "资产负债率", "datatype": "percent", "unit": "ratio"},
                {"slug": "debt_ratio", "name": "重复属性", "datatype": "number"},
            ],
        },
        {"slug": "Enterprise", "name": "重复概念", "kind": "entity"},
        {"slug": "RiskEvent", "name": "风险事件", "kind": "event"},
    ],
    "relations": [
        {
            "slug": "faces",
            "name": "面临",
            "kind": "causal_hypothesis",
            "domain": "Enterprise",
            "range": "RiskEvent",
            "confidence": 0.6,
        },
        {"slug": "faces", "name": "重复关系", "kind": "generic", "domain": "Enterprise", "range": "RiskEvent"},
    ],
    "rules": [
        {
            "slug": "debt_warn",
            "code": "risk_001",
            "name": "负债率预警",
            "when": {"attr": "debt_ratio", "op": ">", "value": 0.75},
            "then": {"level": "HIGH", "action": "CREATE_WARNING"},
        },
        {"slug": "debt_warn", "code": "dup", "name": "重复规则", "when": {}, "then": {}},
    ],
    "terms": [
        {"concept": "Enterprise", "term": "被投企业", "kind": "synonym"},
        {"concept": "Nope", "term": "挂在不存在概念上", "kind": "alias"},
    ],
}


CLASSIFY_OK = {"content": '{"category": "其他", "tags": [], "title": "文档标题"}'}


@pytest.fixture
def gateway_with_extraction():
    content = f"```json\n{json.dumps(EXTRACT, ensure_ascii=False)}\n```"
    return FakeGateway([{"content": content, "prompt_tokens": 500, "completion_tokens": 300}])


def test_extract_creates_draft_with_evidence(db, gateway_with_extraction):
    doc = ingest(db, FakeGateway([CLASSIFY_OK]), "投资企业资产负债率超过75%应预警。".encode(), "制度.md")
    report = extract_from_document(db, gateway_with_extraction, doc.id)

    assert report.ontology_id > 0 and report.version_id > 0
    assert report.model == "fake"
    # 合法候选全部创建
    assert report.created["concepts"] == ["Enterprise", "RiskEvent"]
    assert report.created["relations"] == ["faces"]
    assert report.created["rules"] == ["debt_warn"]
    assert report.created["terms"] == ["被投企业"]
    # 非法候选被跳过且有原因
    reasons = {s["name"]: s["reason"] for s in report.skipped}
    assert "missing/duplicate slug" in reasons.get("重复概念", "")
    assert reasons.get("挂在不存在概念上") == "unknown concept or empty term"
    assert len(report.skipped) >= 3
    # Evidence 全部挂上且待审核
    assert len(report.evidence_ids) == 4  # 2 概念 + 1 关系 + 1 规则；重复候选在证据创建前被跳过
    evs = svc.list_evidence(db, version_id=report.version_id, status="pending")
    assert len(evs) >= 4 and all(e.extraction_method == "llm" for e in evs)
    # 概念携带证据
    ent = next(
        c for c in db.query(svc.Concept).filter(svc.Concept.version_id == report.version_id) if c.slug == "Enterprise"
    )
    assert ent.evidence_id is not None
    # 属性挂在 Enterprise 上（重复属性被跳过）
    assert [a.slug for a in ent.attributes] == ["debt_ratio"]
    # 版本是 draft
    assert db.get(OntologyVersion, report.version_id).status == "draft"


def test_extract_reuses_existing_ontology(db):
    import json as _json

    def fresh_gw():
        payload = f"```json\n{_json.dumps(EXTRACT, ensure_ascii=False)}\n```"
        return FakeGateway([{"content": payload}])

    doc = ingest(db, FakeGateway([CLASSIFY_OK]), "内容".encode(), "a.md")
    ont = svc.create_ontology(db, name="已有本体", slug="existing", description=None, domain=None, created_by=None)
    r1 = extract_from_document(db, fresh_gw(), doc.id, ontology_id=ont.id)
    assert r1.ontology_id == ont.id
    # 第二次抽取复用同一 draft
    r2 = extract_from_document(db, fresh_gw(), doc.id, ontology_id=ont.id)
    assert r2.version_id == r1.version_id
    versions = db.query(OntologyVersion).filter(OntologyVersion.ontology_id == ont.id).all()
    assert len(versions) == 1  # 没有新建版本


def test_extract_unparseable_response(db):
    doc = ingest(db, FakeGateway([CLASSIFY_OK]), "内容".encode(), "x.md")
    from app.ontology.service import OntologyError

    gw = FakeGateway([{"content": "这不是 JSON"}])
    with pytest.raises(OntologyError, match="unparseable"):
        extract_from_document(db, gw, doc.id)


def test_extract_no_model(db):
    doc = ingest(db, FakeGateway([CLASSIFY_OK]), "内容".encode(), "n.md")
    from app.api.routes.llm import get_gateway

    with pytest.raises(NoModelAvailable):
        extract_from_document(db, get_gateway(), doc.id)


def test_extract_document_not_found(db, gateway_with_extraction):
    from app.ontology.service import OntologyError

    with pytest.raises(OntologyError, match="document not found"):
        extract_from_document(db, gateway_with_extraction, 9999)


def test_extract_api(client, db):
    doc = ingest(db, FakeGateway([CLASSIFY_OK]), "投资企业负债率高。".encode(), "api.md")
    # 无模型 → 503
    r = client.post("/api/ontology/extract", json={"document_id": doc.id})
    assert r.status_code == 503
    assert client.post("/api/ontology/extract", json={"document_id": 999}).status_code in (404, 503)
