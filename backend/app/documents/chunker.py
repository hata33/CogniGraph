"""切分：段落感知的滑动窗口。阶段 3 会在此基础上加入 Parent-Child 策略。"""

from dataclasses import dataclass

from app.documents.parser import ParsedDocument


@dataclass
class Chunk:
    seq: int
    content: str
    char_count: int
    page_start: int | None
    page_end: int | None


def chunk_document(doc: ParsedDocument, *, size: int = 800, overlap: int = 120) -> list[Chunk]:
    """先把块拼成带页码区间的文本，再按句子边界切窗口，尽量不在句中截断。"""
    if not doc.blocks:
        return []

    # 每个块在全文中的 [start, end) 与页码
    spans: list[tuple[int, int, int | None]] = []
    parts: list[str] = []
    pos = 0
    for block, page in zip(doc.blocks, doc.page_of_block, strict=True):
        text = block + "\n\n"
        spans.append((pos, pos + len(block), page))
        parts.append(text)
        pos += len(text)
    full = "".join(parts)

    def pages_of(start: int, end: int) -> tuple[int | None, int | None]:
        pages = [p for s, e, p in spans if s < end and e > start and p is not None]
        return (min(pages), max(pages)) if pages else (None, None)

    chunks: list[Chunk] = []
    start = 0
    n = len(full)
    while start < n:
        end = min(start + size, n)
        if end < n:
            # 在窗口末尾附近找最近的换行或句末标点
            window = full[start:end]
            cut = max(window.rfind("\n"), window.rfind("。"), window.rfind("；"), window.rfind(". "))
            if cut > size // 2:
                end = start + cut + 1
        content = full[start:end].strip()
        if content:
            ps, pe = pages_of(start, end)
            chunks.append(Chunk(seq=len(chunks), content=content, char_count=len(content), page_start=ps, page_end=pe))
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return chunks
