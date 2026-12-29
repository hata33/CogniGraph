"""Wiki 服务层：Lint（vendor 机械验证）、Ingest/Query（LLM 编译与合成）。

分层职责：
- store.py：目录协议文件操作（无 LLM）
- 本文件：
  * lint()：subprocess 调 vendor check_evidence.py（纯离线，零模型成本），
    文本报告解析为结构化 dict——grounding 不变式的机械验证入口
  * ingest()：LLM 分诊（New/Update/Disputed/No material）+ 编译文章。
    locate-before-write：生成后必须先 grep raw 验证承重字面量再落盘——
    不通过则拒绝写入（grounding 不变式由编译端保证，lint 端复查）
  * query()：全文检索 wiki + LLM 合成带引用回答。无密钥时返回检索片段
    并如实标注未合成（不做假回答）
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from app.wiki.store import WikiStore

# backend/vendor/karpathy-llm-wiki（与 lightrag 同级，vendor 不修改）
VENDOR_SCRIPT = Path(__file__).resolve().parents[2] / "vendor" / "karpathy-llm-wiki" / "scripts" / "check_evidence.py"


# ---------- Lint：机械 grounding 校验（零模型成本） ----------


def lint(store: WikiStore) -> dict[str, Any]:
    """运行 vendor check_evidence.py，解析文本报告为结构化结果。

    报告三节：Fidelity suspects（疑似未落实字面量）/ Evidence errors
    （无法验证的文章）/ Unreferenced raw files（未被引用的 raw 积压）。
    suspects 是候选不是定论（SKILL.md 明确）——judgment 留给人或后续 LLM。
    """
    store.assert_lintable()
    proc = subprocess.run(  # noqa: S603 — 固定脚本路径，无 shell
        [sys.executable, str(VENDOR_SCRIPT), str(store.root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if proc.returncode != 0 and not proc.stdout:
        raise RuntimeError(f"check_evidence.py failed: {proc.stderr[:300]}")

    articles: dict[str, dict[str, Any]] = {}
    current_article: str | None = None
    section = None

    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if stripped == "## Fidelity suspects":
            section = "suspects"
            continue
        if stripped == "## Evidence errors":
            section = "errors"
            continue
        if stripped == "## Unreferenced raw files":
            section = "unref"
            continue
        if not stripped or stripped.startswith("#"):
            continue
        if stripped == "(none)":
            continue
        if section in ("suspects", "errors") and stripped.startswith("wiki"):
            # vendor 标签是 wiki/<topic>/<file>.md（Windows 下为反斜杠）——统一正斜杠做键
            label = stripped.replace(chr(92), "/")
            current_article = label.removeprefix("wiki/")
            articles.setdefault(
                current_article, {"suspects": [], "evidence_errors": [], "label": label}
            )
            continue
        if section in ("suspects", "errors") and stripped.startswith("- ") and current_article:
            key = "suspects" if section == "suspects" else "evidence_errors"
            articles[current_article][key].append(stripped[2:])

    n_articles = len(list(store.list_articles()))
    return {
        "n_articles": n_articles,
        "articles": {
            name: {
                "suspects": a["suspects"],
                "evidence_errors": a["evidence_errors"],
                "clean": not a["suspects"] and not a["evidence_errors"],
            }
            for name, a in articles.items()
        },
        "missing_from_report": [
            p.relative_to(store.wiki_dir).as_posix()
            for p in store.list_articles()
            if p.name not in articles and p.parent.name + "/" + p.name not in articles
        ],
        "raw_stdout": proc.stdout,
    }


# ---------- Ingest：LLM 编译（需密钥） ----------


def ingest(
    store: WikiStore,
    *,
    topic: str,
    slug: str,
    content: str,
    source_url: str,
    published: str | None = None,
) -> dict[str, Any]:
    """完整 Ingest：存 raw → LLM 分诊编译 → 更新 index/log。

    无密钥：走 store.ingest_no_model_fallback（raw 照存，编译 pending）。
    """
    from app.llm.router import NoModelAvailable

    store.ensure_initialized()
    raw_path = store.save_raw(
        topic=topic, slug=slug, content=content, source_url=source_url, published=published
    )
    raw_rel = raw_path.relative_to(store.root).as_posix()
    try:
        from app.api.routes.llm import get_gateway

        gateway = get_gateway()
    except NoModelAvailable as e:
        return store.ingest_no_model_fallback(
            topic=topic, slug=slug, content=content, source_url=source_url, reason=e
        )

    # 现有 wiki 上下文（分诊需要知道已有什么）
    existing = "\n".join(
        f"--- {p.relative_to(store.wiki_dir).as_posix()} ---\n{p.read_text(encoding='utf-8')[:2000]}"
        for p in store.list_articles()
    )
    skill = (VENDOR_SCRIPT.parent.parent / "SKILL.md").read_text(encoding="utf-8")
    article_tpl = (
        VENDOR_SCRIPT.parent.parent / "references" / "article-template.md"
    ).read_text(encoding="utf-8")

    prompt = (
        "你在维护一个 Karpathy 式 LLM wiki。按以下 SKILL 契约对新来源做分诊与编译。\n\n"
        f"## SKILL（关键规则摘录）\n{skill[:6000]}\n\n"
        f"## 文章模板\n{article_tpl}\n\n"
        f"## 现有 wiki 内容\n{existing or '（空，首个来源）'}\n\n"
        f"## 新来源（{raw_rel}）\n{content[:12000]}\n\n"
        "输出 JSON：{\"disposition\": \"new|update|disputed|no_material\","
        " \"articles\": [{\"topic\": ..., \"filename\": ..., \"title\": ..., \"summary\": ..., \"body\": ...}]}\n"
        "body 按模板格式，含 Raw 字段指向 " + raw_rel + "。"
        "每个承重数字/日期/引文必须逐字来自新来源。无新知识时 disposition=no_material、articles 为空。"
    )
    from app.llm.router import NoModelAvailable  # noqa: F811

    try:
        result = gateway.chat(
            [{"role": "user", "content": prompt}], task="agent", temperature=0.2, json_mode=True
        )
    except NoModelAvailable as e:
        return store.ingest_no_model_fallback(
            topic=topic, slug=slug, content=content, source_url=source_url, reason=e
        )

    import json as _json

    try:
        plan = _json.loads(getattr(result, "content", "{}"))
    except (ValueError, TypeError):
        return {"raw_saved": raw_rel, "compile": "error", "reason": "模型输出非合法 JSON"}

    disposition = plan.get("disposition", "no_material")
    written: list[str] = []
    from datetime import date as _date

    for art in plan.get("articles") or []:
        body = art.get("body") or ""
        if not _grounded(body, raw_path):
            continue  # locate-before-write：承重字面量未在 raw 中定位 → 拒写该文
        path = store.save_article(topic=art.get("topic", topic), filename=art.get("filename", slug), body=body)
        written.append(path.relative_to(store.wiki_dir).as_posix())
        store.index_upsert(
            topic=art.get("topic", topic),
            title=art.get("title", art.get("filename", slug)),
            filename=path.name,
            summary=art.get("summary", ""),
            updated=_date.today().isoformat(),
        )
    if not written and disposition != "no_material":
        disposition = f"{disposition} (compile rejected: grounding)"
    store.log_append(
        f"## [{_date.today().isoformat()}] ingest | {raw_rel}\n"
        f"- Disposition: {disposition}\n"
        f"- Raw: {raw_rel}\n"
        + "".join(f"- Updated: {w}\n" for w in written)
    )
    return {"raw_saved": raw_rel, "compile": "done", "disposition": disposition, "articles": written}


def _grounded(body: str, raw_path: Path) -> bool:
    """locate-before-write 粗校验：body 中的 ISO 日期与高信号数字在 raw 中逐字可寻。

    完整校验由 lint（vendor 脚本）复查；此处是编译端的第一道闸——
    明显编造（raw 里完全没有的字面量）在写入前就被拒。
    """
    import re

    raw = raw_path.read_text(encoding="utf-8")
    candidates: list[str] = []
    candidates += re.findall(r"\d{4}-\d{2}(?:-\d{2})?", body)
    candidates += re.findall(r"\d+(?:\.\d+)?%", body)
    candidates += re.findall(r"\d+(?:,\d{3})+", body)
    return all(c in raw for c in candidates)


# ---------- Query：检索 + 合成 ----------


def query(store: WikiStore, question: str, *, top_n: int = 5) -> dict[str, Any]:
    """全文检索 wiki + LLM 合成带引用回答。

    无密钥：返回命中片段与 synthesized=False（如实降级，不做假回答）。
    wiki 未初始化：提示先 ingest（SKILL.md 规定，不自动创建）。
    """
    store.assert_queryable()
    hits = _search_wiki(store, question, top_n=top_n)
    if not hits:
        return {"answer": None, "hits": [], "synthesized": False, "note": "wiki 中未检索到相关内容"}

    from app.llm.router import NoModelAvailable

    try:
        from app.api.routes.llm import get_gateway

        gateway = get_gateway()
        context = "\n\n".join(f"### {rel}\n{text}" for rel, text in hits)
        prompt = (
            "根据以下 wiki 文章回答问题，优先引用 wiki 内容而非你自己的知识，"
            "引用使用 markdown 链接 [标题](wiki/相对路径)。\n\n"
            f"## Wiki 文章\n{context}\n\n## 问题\n{question}\n\n## 回答\n"
        )
        answer = gateway.chat([{"role": "user", "content": prompt}], task="agent", temperature=0.2)
        return {"answer": getattr(answer, "content", None), "hits": [h[0] for h in hits], "synthesized": True}
    except NoModelAvailable:
        return {
            "answer": None,
            "hits": [h[0] for h in hits],
            "synthesized": False,
            "note": "模型不可用：未合成回答，以下为命中的 wiki 片段（如实降级）",
        }


def _search_wiki(store: WikiStore, question: str, *, top_n: int) -> list[tuple[str, str]]:
    """关键词全文检索（SKILL.md：此规模下 grep 优先于向量检索）。"""
    import re as _re

    terms = [t for t in _re.split(r"[\s，。？?!]+", question) if len(t) >= 2][:8]
    scored: list[tuple[int, str, str]] = []
    for p in store.list_articles():
        text = p.read_text(encoding="utf-8")
        rel = p.relative_to(store.root).as_posix()
        score = sum(text.count(t) for t in terms)
        if score > 0:
            scored.append((score, rel, text))
    scored.sort(key=lambda x: -x[0])
    return [(rel, text[:3000]) for _, rel, text in scored[:top_n]]
