import io
import json

import httpx
import pytest
from docx import Document as DocxDocument

from app.documents.service import ingest, to_dict
from app.llm.gateway import LLMGateway

TEXT = "# 投资管理制度\n\n" + "\n\n".join(f"第{i}条 投资企业应按季度报送财务数据。" for i in range(1, 60))


def test_ingest_text_without_llm_stays_chunked(db, gateway):
    doc = ingest(db, gateway, TEXT.encode(), "policy.md")
    assert doc.status == "chunked"
    assert doc.file_type == "md" and doc.char_count > 0
    assert len(doc.chunks) >= 2
    assert doc.category is None and doc.tags == ""
    assert to_dict(doc)["tags"] == []


def test_ingest_unsupported_type_raises(db, gateway):
    from app.documents.parser import UnsupportedFileType

    with pytest.raises(UnsupportedFileType):
        ingest(db, gateway, b"MZ", "tool.exe")


def test_ingest_broken_pdf_marks_failed(db, gateway):
    doc = ingest(db, gateway, b"not a pdf", "bad.pdf")
    assert doc.status == "failed" and "parse failed" in doc.error


def test_ingest_docx(db, gateway):
    d = DocxDocument()
    d.add_paragraph("投资企业应建立健全风险管理体系。")
    buf = io.BytesIO()
    d.save(buf)
    doc = ingest(db, gateway, buf.getvalue(), "rule.docx")
    assert doc.status == "chunked" and doc.chunks[0].content.startswith("投资企业")


def test_ingest_classifies_when_llm_available(db, monkeypatch, registry):
    monkeypatch.setenv("TEST_CHAT_KEY", "k")
    payload = {"title": "投资管理办法", "category": "投资管理制度", "tags": ["投资关系", "资产负债率"]}
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": json.dumps(payload)}}],
                    "usage": {},
                },
            )
        )
    )
    gw = LLMGateway(registry, client=client)
    doc = ingest(db, gw, TEXT.encode(), "policy.md")
    assert doc.status == "indexed"
    assert doc.title == "投资管理办法" and doc.category == "投资管理制度"
    assert doc.tags == "投资关系,资产负债率"
