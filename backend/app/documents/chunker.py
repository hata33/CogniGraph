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
    kind: str = "window"  # window / semantic / parent / child
    parent_index: int | None = None  # child → 同列表中 parent 的下标（入库前）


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


# ---------- 语义切分（阶段 3） ----------


def split_sentences(text: str) -> list[str]:
    """中英文句子切分。保留分隔符，空句丢弃。"""
    import re

    parts = re.split(r"(?<=[。！？；.!?])\s*", text)
    return [p.strip() for p in parts if p.strip()]


def chunk_semantic(
    doc: ParsedDocument,
    *,
    max_size: int = 800,
    min_size: int = 120,
    threshold: float = 0.35,
    dim: int = 256,
) -> list[Chunk]:
    """语义切分：相邻句子组的嵌入相似度骤降处断开。

    HashingEmbedder 的余弦在这里只作"话题变化"的弱信号——足够把
    「财务风险」和「Agent 技术」这类主题切换切开，不追求真语义。
    有密钥时可换 APIEmbedder 提升边界质量（embed() 接口相同）。
    """
    from app.rag.vector import HashingEmbedder, cosine

    full = "\n\n".join(doc.blocks)
    sentences = split_sentences(full)
    if not sentences:
        return []

    embedder = HashingEmbedder(dim=dim)
    vecs = embedder.embed_batch(sentences)

    # 相邻句子相似度；在低相似度处断开
    groups: list[list[str]] = []
    cur: list[str] = [sentences[0]]
    for i in range(1, len(sentences)):
        sim = cosine(vecs[i - 1], vecs[i])
        cur_chars = sum(len(s) for s in cur)
        if sim < threshold and cur_chars >= min_size:
            groups.append(cur)
            cur = [sentences[i]]
        else:
            cur.append(sentences[i])
            if cur_chars >= max_size:
                groups.append(cur)
                cur = []
    if cur:
        groups.append(cur)

    # 组内超出 max_size 时退回窗口切分
    chunks: list[Chunk] = []
    spans: list[tuple[int, int, int | None]] = []
    parts: list[str] = []
    pos = 0
    for block, page in zip(doc.blocks, doc.page_of_block, strict=True):
        spans.append((pos, pos + len(block), page))
        parts.append(block + "\n\n")
        pos += len(block) + 2

    def pages_of(text: str) -> tuple[int | None, int | None]:
        start = full.find(text[:50]) if text else -1
        if start < 0:
            return (None, None)
        pages = [p for s, e, p in spans if s <= start < e]
        return (pages[0], pages[-1]) if pages else (None, None)

    for group in groups:
        text = "".join(group)
        for piece in _fit_window(text, max_size):
            piece = piece.strip()
            if piece:
                ps, pe = pages_of(piece)
                chunks.append(
                    Chunk(
                        seq=len(chunks),
                        content=piece,
                        char_count=len(piece),
                        page_start=ps,
                        page_end=pe,
                        kind="semantic",
                    )
                )
    return chunks


def _fit_window(text: str, max_size: int) -> list[str]:
    if len(text) <= max_size:
        return [text]
    out: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_size, len(text))
        window = text[start:end]
        cut = max(window.rfind("。"), window.rfind("\n"), window.rfind("；"))
        if cut > max_size // 2:
            end = start + cut + 1
        out.append(text[start:end])
        if end >= len(text):
            break
        start = end
    return out


# ---------- Parent-Child 切分（阶段 3） ----------


def chunk_parent_child(
    doc: ParsedDocument,
    *,
    parent_size: int = 800,
    child_size: int = 220,
    overlap: int = 40,
) -> list[Chunk]:
    """父子分块：child（小、精确）用于检索命中，parent（大、完整）用于拼上下文。

    返回扁平列表：先全部 parent（kind="parent"），再全部 child（kind="child"，
    parent_index 指向同列表中的 parent 下标）。service 层负责两段入库并回填 parent_id。
    """
    parents = chunk_document(doc, size=parent_size, overlap=0)
    for p in parents:
        p.kind = "parent"
    chunks: list[Chunk] = list(parents)
    for p_idx, p in enumerate(parents):
        for piece in _fit_window_overlap(p.content, child_size, overlap):
            piece = piece.strip()
            if not piece:
                continue
            chunks.append(
                Chunk(
                    seq=len(chunks),
                    content=piece,
                    char_count=len(piece),
                    page_start=p.page_start,
                    page_end=p.page_end,
                    kind="child",
                    parent_index=p_idx,
                )
            )
    return chunks


def _fit_window_overlap(text: str, size: int, overlap: int) -> list[str]:
    if len(text) <= size:
        return [text]
    out: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        window = text[start:end]
        cut = max(window.rfind("。"), window.rfind("\n"), window.rfind("；"))
        if cut > size // 2:
            end = start + cut + 1
        out.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return out
