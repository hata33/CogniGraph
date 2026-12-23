import io

from docx import Document as DocxDocument


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_llm_models_and_route_without_keys(client):
    models = client.get("/api/llm/models").json()["models"]
    assert models and all(m["available"] is False for m in models)
    assert client.get("/api/llm/route", params={"task": "chat"}).json()["chain"] == []


def test_llm_chat_without_keys_is_503(client):
    r = client.post("/api/llm/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert r.status_code == 503


def test_llm_route_unknown_model_is_400(client):
    assert client.get("/api/llm/route", params={"model": "nope"}).status_code == 400


def test_text_upload_list_detail_delete(client):
    text = "# 制度\n\n" + "\n\n".join(f"第{i}条 内容。" for i in range(1, 80))
    r = client.post("/api/documents/text", json={"filename": "policy", "content": text})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "chunked" and body["chunk_count"] >= 1 and body["file_type"] == "md"

    listed = client.get("/api/documents").json()["documents"]
    assert [d["id"] for d in listed] == [body["id"]]

    detail = client.get(f"/api/documents/{body['id']}").json()
    assert detail["chunks"][0]["seq"] == 0

    assert client.get("/api/documents/9999").status_code == 404
    assert client.delete(f"/api/documents/{body['id']}").status_code == 204
    assert client.get("/api/documents").json()["documents"] == []


def test_file_upload_docx(client):
    d = DocxDocument()
    d.add_paragraph("投资企业应按季度报送财务数据。")
    buf = io.BytesIO()
    d.save(buf)
    r = client.post("/api/documents", files={"file": ("rule.docx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 201, r.text
    assert r.json()["file_type"] == "docx"


def test_unsupported_file_is_415(client):
    r = client.post("/api/documents", files={"file": ("a.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415


def test_logs_empty(client):
    assert client.get("/api/llm/logs").json() == {"logs": []}
