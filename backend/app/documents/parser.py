"""文档解析：统一输出「带页码的文本块」列表，屏蔽格式差异。"""

from dataclasses import dataclass, field
from pathlib import Path

from docx import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from pypdf import PdfReader


class UnsupportedFileType(ValueError):
    pass


class ParseError(RuntimeError):
    pass


@dataclass
class ParsedDocument:
    file_type: str
    blocks: list[str] = field(default_factory=list)  # 段落级文本块
    page_of_block: list[int | None] = field(default_factory=list)  # 与 blocks 对齐；无法分页时为 None
    page_count: int | None = None

    @property
    def text(self) -> str:
        return "\n\n".join(self.blocks)

    @property
    def char_count(self) -> int:
        return sum(len(b) for b in self.blocks)


SUPPORTED_TYPES = {".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx", ".md": "md", ".txt": "txt"}


def detect_type(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    try:
        return SUPPORTED_TYPES[suffix]
    except KeyError as e:
        raise UnsupportedFileType(f"unsupported file type: {suffix or filename}") from e


def parse_file(path: Path, file_type: str) -> ParsedDocument:
    parsers = {"pdf": _parse_pdf, "docx": _parse_docx, "xlsx": _parse_xlsx, "md": _parse_text, "txt": _parse_text}
    try:
        return parsers[file_type](path)
    except UnsupportedFileType:
        raise
    except Exception as e:  # 统一成 ParseError，调用方不必了解各库的异常类型
        raise ParseError(f"failed to parse {path.name}: {e}") from e


def _parse_pdf(path: Path) -> ParsedDocument:
    reader = PdfReader(str(path))
    doc = ParsedDocument(file_type="pdf", page_count=len(reader.pages))
    for i, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        for para in _split_paragraphs(text):
            doc.blocks.append(para)
            doc.page_of_block.append(i)
    return doc


def _parse_docx(path: Path) -> ParsedDocument:
    d = DocxDocument(str(path))
    doc = ParsedDocument(file_type="docx")
    # 按正文顺序遍历段落与表格，保持相对位置
    for item in d.element.body.iterchildren():
        tag = item.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = Paragraph(item, d).text.strip()
            if text:
                doc.blocks.append(text)
                doc.page_of_block.append(None)
        elif tag == "tbl":
            table = Table(item, d)
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                doc.blocks.append(" | ".join(cells))
                doc.page_of_block.append(None)
    return doc


def _parse_xlsx(path: Path) -> ParsedDocument:
    """每个 sheet 视为一「页」：首行作为表头，后续每行转成 `a | b | c`。"""
    wb = load_workbook(str(path), read_only=True, data_only=True)
    doc = ParsedDocument(file_type="xlsx", page_count=len(wb.sheetnames))
    for idx, ws in enumerate(wb.worksheets, start=1):
        header = None
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v).strip() for v in row]
            if not any(cells):
                continue
            if header is None:
                header = cells
                doc.blocks.append(f"[Sheet: {ws.title}] " + " | ".join(cells))
            else:
                doc.blocks.append(" | ".join(cells))
            doc.page_of_block.append(idx)
    wb.close()
    return doc


def _parse_text(path: Path) -> ParsedDocument:
    doc = ParsedDocument(file_type=path.suffix.lower().lstrip("."))
    for para in _split_paragraphs(path.read_text(encoding="utf-8", errors="replace")):
        doc.blocks.append(para)
        doc.page_of_block.append(None)
    return doc


def _split_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in text.split("\n") if p.strip()]
