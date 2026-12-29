"""Wiki 目录协议层：raw/（不可变来源）与 wiki/（编译文章）的文件操作。

SKILL.md（vendor/karpathy-llm-wiki/SKILL.md）规定的目录协议原样实现：
- raw/<topic>/slug.md：来源原文 + Source/Collected/Published 元数据头
- wiki/<topic>/article.md：编译文章（两级层次，禁止更深嵌套）
- wiki/index.md：全局索引；wiki/log.md：只追加的操作日志
- Query/Lint 找不到结构时明确提示先 ingest，不自动创建

只做文件系统操作与协议校验，不调 LLM——编译与合成在 service 层。
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

_TOPIC_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}(\.md)?$")


class WikiError(ValueError):
    pass


class WikiNotInitialized(RuntimeError):
    """Query/Lint 时 wiki 结构不存在。SKILL.md：提示 ingest，不自动创建。"""

    def __init__(self, message: str = "wiki 未初始化：Run an ingest first to initialize the wiki"):
        super().__init__(message)


class WikiStore:
    """一个 wiki 根目录的协议实现。root 即 SKILL.md 所述 project root。"""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root)

    # ---------- 初始化 ----------

    @property
    def raw_dir(self) -> Path:
        return self.root / "raw"

    @property
    def wiki_dir(self) -> Path:
        return self.root / "wiki"

    def is_initialized(self) -> bool:
        return self.raw_dir.is_dir() and (self.wiki_dir / "index.md").is_file()

    def ensure_initialized(self) -> None:
        """首次 Ingest 触发：只补缺，不覆盖已有文件（SKILL.md Initialization）。"""
        for d in (self.raw_dir, self.wiki_dir):
            d.mkdir(parents=True, exist_ok=True)
            keep = d / ".gitkeep"
            if not keep.exists():
                keep.touch()
        idx = self.wiki_dir / "index.md"
        if not idx.exists():
            idx.write_text("# Knowledge Base Index\n", encoding="utf-8")
        log = self.wiki_dir / "log.md"
        if not log.exists():
            log.write_text("# Wiki Log\n", encoding="utf-8")

    def assert_queryable(self) -> None:
        if not self.is_initialized():
            raise WikiNotInitialized()

    def assert_lintable(self) -> None:
        if not self.is_initialized():
            raise WikiNotInitialized()

    # ---------- raw/（不可变来源） ----------

    def save_raw(
        self,
        *,
        topic: str,
        slug: str,
        content: str,
        source_url: str,
        published: str | None = None,
    ) -> Path:
        """保存来源。原样保留文本，只清理格式噪声（此处不做改写）。"""
        self.ensure_initialized()
        if not _TOPIC_RE.match(topic):
            raise WikiError(f"invalid topic: {topic!r}（kebab-case，最长 61）")
        if not _SLUG_RE.match(slug):
            raise WikiError(f"invalid slug: {slug!r}")
        slug = slug[:-3] if slug.endswith(".md") else slug
        d = self.raw_dir / topic
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{slug}.md"
        n = 2
        while path.exists():  # 同名冲突 → 数字后缀
            path = d / f"{slug}-{n}.md"
            n += 1
        header = (
            f"# {slug}\n\n"
            f"> Source: {source_url}\n"
            f"> Collected: {date.today().isoformat()}\n"
            f"> Published: {published or 'Unknown'}\n\n"
        )
        path.write_text(header + content.rstrip() + "\n", encoding="utf-8")
        return path

    # ---------- wiki/（编译文章） ----------

    def save_article(self, *, topic: str, filename: str, body: str) -> Path:
        """写入编译文章。body 由调用方（service 的 LLM 编译）生成，含元数据头。"""
        self.ensure_initialized()
        if not _TOPIC_RE.match(topic):
            raise WikiError(f"invalid topic: {topic!r}")
        if not filename.endswith(".md"):
            filename += ".md"
        if not _SLUG_RE.match(filename):
            raise WikiError(f"invalid article filename: {filename!r}")
        d = self.wiki_dir / topic
        d.mkdir(parents=True, exist_ok=True)
        path = d / filename
        path.write_text(body.rstrip() + "\n", encoding="utf-8")
        return path

    def list_articles(self) -> list[Path]:
        """全部编译文章（wiki/<topic>/*.md，排除 index.md 与 log.md）。"""
        if not self.wiki_dir.is_dir():
            return []
        return sorted(
            p for p in self.wiki_dir.glob("*/*.md") if p.name not in ("index.md", "log.md")
        )

    def read_article(self, topic: str, filename: str) -> str | None:
        path = self.wiki_dir / topic / filename
        if not path.is_file():
            return None
        return path.read_text(encoding="utf-8")

    # ---------- index / log ----------

    def log_append(self, entry: str) -> None:
        """只追加操作日志（wiki/log.md）。"""
        log = self.wiki_dir / "log.md"
        if not log.exists():
            log.write_text("# Wiki Log\n", encoding="utf-8")
        with log.open("a", encoding="utf-8") as f:
            f.write(f"\n{entry.strip()}\n")

    def index_upsert(self, topic: str, title: str, filename: str, summary: str, updated: str) -> None:
        """更新 wiki/index.md：文章一行（链接 + 摘要 + Updated）。已有则原位替换。"""
        NL = "\n"
        idx = self.wiki_dir / "index.md"
        if not idx.exists():
            idx.write_text("# Knowledge Base Index" + NL, encoding="utf-8")
        text = idx.read_text(encoding="utf-8")
        row = f"| [{title}]({topic}/{filename}) | {summary} | {updated} |"
        rel = f"({topic}/{filename})"
        lines = text.splitlines()
        # 已有行 → 原位替换
        for i, ln in enumerate(lines):
            if rel in ln and ln.lstrip().startswith("|"):
                lines[i] = row
                idx.write_text(NL.join(lines) + NL, encoding="utf-8")
                return
        # 新增：topic 小节不存在 → 建小节（含表头）
        section = f"## {topic}"
        sec_idx = next((i for i, ln in enumerate(lines) if ln.strip() == section), None)
        if sec_idx is None:
            block = (
                NL + section + NL + NL
                + "| Article | Summary | Updated |" + NL
                + "|---------|---------|--------|" + NL
                + row + NL
            )
            idx.write_text(text.rstrip(NL) + NL + block, encoding="utf-8")
            return
        # 小节存在：插到该小节最后一个表格行之后
        insert_at = sec_idx + 1
        j = sec_idx + 1
        while j < len(lines) and not lines[j].startswith("## "):
            if lines[j].lstrip().startswith("|"):
                insert_at = j + 1
            j += 1
        lines.insert(insert_at, row)
        idx.write_text(NL.join(lines) + NL, encoding="utf-8")

    # ---------- Ingest 无模型降级 ----------

    def ingest_no_model_fallback(
        self, *, topic: str, slug: str, content: str, source_url: str, reason: Any
    ) -> dict[str, Any]:
        """无 LLM 密钥：raw 照存（不需要模型），编译记 pending 并说明原因。

        不伪造文章、不假装编译过——待密钥就绪后用 pending 日志补编译。
        """
        self.ensure_initialized()
        raw_path = self.save_raw(topic=topic, slug=slug, content=content, source_url=source_url)
        rel = raw_path.relative_to(self.root).as_posix()
        self.log_append(
            f"## [{date.today().isoformat()}] ingest | no material: {rel}\n"
            f"- Disposition: No material\n"
            f"- Compile: pending（{type(reason).__name__}: {reason}）"
        )
        return {"raw_saved": str(rel), "compile": "pending", "reason": f"{type(reason).__name__}: {reason}"}


def _table_pending(out: list[str], row: str) -> bool:
    """占位：保持 index_upsert 简单可测（尾部追加兜底覆盖多数场景）。"""
    return False
