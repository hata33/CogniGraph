"""本体 API：状态码、只读保护、规则 apply 端点。"""

import pytest

from app.ontology import service as svc


@pytest.fixture
def client_with_ont(client, db):
    o = svc.create_ontology(db, name="T", slug="t", description=None, domain=None, created_by=None)
    vid = db.query(svc.OntologyVersion).filter(svc.OntologyVersion.ontology_id == o.id).one().id
    ent = svc.create_concept(db, vid, {"slug": "Enterprise", "name": "企业"})
    svc.add_attribute(
        db, vid, ent.id, {"slug": "debt_ratio", "name": "资产负债率", "datatype": "percent", "max_value": 1}
    )
    svc.create_rule(
        db,
        vid,
        {
            "slug": "debt",
            "code": "R1",
            "name": "r",
            "when": {"attr": "debt_ratio", "op": ">", "value": 0.75},
            "then": {"level": "HIGH"},
        },
    )
    return client, o.id, vid, ent.id


def test_list_and_get(client_with_ont):
    c, oid, vid, _ = client_with_ont
    r = c.get("/api/ontology/ontologies")
    assert r.status_code == 200 and r.json()["ontologies"][0]["draft_version_id"] == vid
    r = c.get(f"/api/ontology/versions/{vid}?full=true")
    assert r.status_code == 200
    body = r.json()
    assert body["counts"] == {"concepts": 1, "relations": 0, "rules": 1, "capabilities": 0, "instances": 0}
    assert body["concepts"][0]["attributes"][0]["slug"] == "debt_ratio"
    assert c.get("/api/ontology/versions/999").status_code == 404
    assert c.get("/api/ontology/ontologies/999").status_code == 404


def test_create_duplicate_slug_returns_409_with_message(client_with_ont):
    c, _, vid, _ = client_with_ont
    r = c.post(f"/api/ontology/versions/{vid}/concepts", json={"slug": "Enterprise", "name": "dup"})
    assert r.status_code == 409 and "slug" in r.json()["detail"]["message"]


def test_publish_then_write_is_409(client_with_ont):
    c, oid, vid, _ = client_with_ont
    r = c.post(f"/api/ontology/versions/{vid}/publish", json={"published_by": "boss"})
    assert r.status_code == 200 and r.json()["status"] == "published"
    r = c.post(f"/api/ontology/versions/{vid}/concepts", json={"slug": "X", "name": "X"})
    assert r.status_code == 409
    r = c.get(f"/api/ontology/ontologies/{oid}")
    assert r.json()["published_version_id"] == vid and r.json()["draft_version_id"] is None

    r = c.post(f"/api/ontology/ontologies/{oid}/versions", json={"notes": "v2"})
    assert r.status_code == 201 and r.json()["parent_version_id"] == vid
    r = c.get(f"/api/ontology/ontologies/{oid}/versions")
    assert [v["status"] for v in r.json()["versions"]] == ["published", "draft"]


def test_publish_invalid_returns_422_with_issues(client_with_ont):
    c, _, vid, _ = client_with_ont
    c.post(f"/api/ontology/versions/{vid}/relations", json={"slug": "bad", "name": "bad", "domain_id": 1})
    r = c.post(f"/api/ontology/versions/{vid}/publish", json={})
    assert r.status_code == 422
    assert any(i["code"] == "relation.bad_range" for i in r.json()["detail"]["issues"])


def test_apply_and_evaluate(client_with_ont):
    c, _, vid, _ = client_with_ont
    r = c.post(f"/api/ontology/versions/{vid}/rules/apply", json={"facts": {"debt_ratio": 0.8}})
    assert r.status_code == 200
    assert r.json()["count"] == 1 and r.json()["hits"][0]["matched"] == ["debt_ratio > 0.75"]

    r = c.post("/api/ontology/rules/1/evaluate", json={"facts": {"x": 1}})
    assert r.json()["hit"] is False and r.json()["missing_attrs"] == ["debt_ratio"]
    assert c.post("/api/ontology/rules/99/evaluate", json={"facts": {}}).status_code == 404


def test_instance_crud_and_validation_endpoint(client_with_ont):
    c, _, vid, ent_id = client_with_ont
    r = c.post(
        f"/api/ontology/versions/{vid}/instances",
        json={"concept_id": ent_id, "name": "A", "attributes": {"debt_ratio": 0.5}},
    )
    assert r.status_code == 201, r.text
    iid = r.json()["id"]
    r = c.post(
        f"/api/ontology/versions/{vid}/instances",
        json={"concept_id": ent_id, "name": "B", "attributes": {"debt_ratio": 5}},
    )
    assert r.status_code == 422
    assert c.get(f"/api/ontology/versions/{vid}/instances?concept=Enterprise").json()["instances"][0]["id"] == iid
    assert c.get(f"/api/ontology/versions/{vid}/instances?concept=Nope").status_code == 404
    assert c.post(f"/api/ontology/versions/{vid}/instances/{iid}/validate", json={}).json()["ok"] is True
    assert c.delete(f"/api/ontology/versions/{vid}/instances/{iid}").status_code == 204
    assert c.get(f"/api/ontology/versions/{vid}/instances").json()["instances"] == []


def test_evidence_endpoints(client_with_ont):
    c, _, vid, _ = client_with_ont
    r = c.post("/api/ontology/evidence", json={"version_id": vid, "source_text": "原文"})
    assert r.status_code == 201
    eid = r.json()["id"]
    assert len(c.get("/api/ontology/evidence?status=pending").json()["evidence"]) == 1
    r = c.post(f"/api/ontology/evidence/{eid}/review", json={"status": "accepted"})
    assert r.status_code == 200 and r.json()["review_status"] == "accepted"
    assert c.post(f"/api/ontology/evidence/{eid}/review", json={"status": "nope"}).status_code == 400


def test_diff_endpoint(client_with_ont):
    c, oid, vid, _ = client_with_ont
    c.post(f"/api/ontology/versions/{vid}/publish", json={})
    v2 = c.post(f"/api/ontology/ontologies/{oid}/versions", json={}).json()["id"]
    c.post(f"/api/ontology/versions/{v2}/concepts", json={"slug": "New", "name": "New"})
    r = c.get(f"/api/ontology/versions/{vid}/diff/{v2}")
    assert r.json()["added"]["concepts"] == ["New"]
    assert c.get("/api/ontology/versions/vid/diff/1").status_code == 422
