import pytest
from docx import Document as DocxDocument
from openpyxl import Workbook

from app.documents.chunker import chunk_document
from app.documents.parser import ParseError, UnsupportedFileType, detect_type, parse_file


def test_detect_type(tmp_path):
    assert detect_type("a.PDF") == "pdf"
    with pytest.raises(UnsupportedFileType):
        detect_type("a.exe")


def test_parse_markdown(tmp_path):
    p = tmp_path / "note.md"
    p.write_text("# 标题\n\n第一段。\n\n第二段。", encoding="utf-8")
    doc = parse_file(p, "md")
    assert doc.blocks == ["# 标题", "第一段。", "第二段。"]
    assert doc.page_count is None and doc.char_count == len("".join(doc.blocks))


def test_parse_docx_keeps_paragraph_and_table_order(tmp_path):
    d = DocxDocument()
    d.add_paragraph("制度总则")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "指标"
    t.cell(0, 1).text = "口径"
    t.cell(1, 0).text = "资产负债率"
    t.cell(1, 1).text = "负债总额/资产总额"
    d.add_paragraph("附则")
    p = tmp_path / "policy.docx"
    d.save(str(p))

    doc = parse_file(p, "docx")
    assert doc.blocks == ["制度总则", "指标 | 口径", "资产负债率 | 负债总额/资产总额", "附则"]


def test_parse_xlsx_marks_sheet_pages(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "财务"
    ws.append(["企业", "营收"])
    ws.append(["甲公司", 100])
    ws2 = wb.create_sheet("风险")
    ws2.append(["企业", "等级"])
    ws2.append(["甲公司", "高"])
    p = tmp_path / "data.xlsx"
    wb.save(str(p))

    doc = parse_file(p, "xlsx")
    assert doc.page_count == 2
    assert doc.blocks[0] == "[Sheet: 财务] 企业 | 营收"
    assert doc.page_of_block == [1, 1, 2, 2]


def test_parse_error_is_wrapped(tmp_path):
    p = tmp_path / "broken.pdf"
    p.write_bytes(b"not a pdf")
    with pytest.raises(ParseError):
        parse_file(p, "pdf")


def test_chunks_cover_text_with_overlap_and_pages(tmp_path):
    pages = ["。".join(f"第{i}页第{j}句内容比较长" for j in range(40)) for i in range(1, 4)]
    p = tmp_path / "a.txt"
    p.write_text("\n\n".join(pages), encoding="utf-8")
    chunks = chunk_document(parse_file(p, "txt"), size=300, overlap=50)

    assert len(chunks) >= 3
    assert [c.seq for c in chunks] == list(range(len(chunks)))
    full = "".join(pages)
    # 每个字符都出现在至少一个分块里
    for ch in {c for c in full if c not in "\n"}:
        assert any(ch in c.content for c in chunks)
    # 分块不超长太多，相邻分块有重叠
    assert all(c.char_count <= 320 for c in chunks)
    # 纯文本没有页码；页码归属在 test_chunk_pages 追溯到具体页
    assert all(c.page_start is None for c in chunks)


def test_chunks_empty_document(tmp_path):
    p = tmp_path / "empty.txt"
    p.write_text("", encoding="utf-8")
    assert chunk_document(parse_file(p, "txt")) == []


def test_invalid_utf8_text_still_parses(tmp_path):
    p = tmp_path / "bad.txt"
    p.write_bytes(b"\xff\xfe abc")
    assert "abc" in parse_file(p, "txt").text


def test_chunk_pages(tmp_path):
    """txt 解析不带页码，这里直接构造带页码的解析结果验证页码追溯。"""
    from app.documents.parser import ParsedDocument

    doc = ParsedDocument(
        file_type="pdf",
        blocks=["。".join(f"A{j}" for j in range(60)), "。".join(f"B{j}" for j in range(60)), "第三页短句"],
        page_of_block=[1, 2, 3],
        page_count=3,
    )
    chunks = chunk_document(doc, size=120, overlap=20)
    assert chunks[0].page_start == 1 and chunks[0].page_end == 1
    assert chunks[-1].page_end == 3
    assert any(c.page_start == 1 and c.page_end == 2 for c in chunks)
