"""AI 自动建模抽取：文档 → 本体候选（概念 / 关系 / 规则 / 术语）+ Evidence。

定位（08/10 文档 + Demo 01）：LLM 只产候选，全部挂 Evidence（review_status=pending），
进入 draft 版本，经校验 + 人工审核才能发布。抽取失败或候选非法会被跳过并记录，
不中断整批。

无模型密钥时 gateway 抛 NoModelAvailable → API 层返回 503。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.llm.gateway import LLMGateway
from app.models import Document
from app.ontology import service as svc
from app.ontology.service import OntologyError

EXTRACTION_PROMPT = """你是领域本体建模专家。阅读下面的文档，抽取领域本体候选。

文档标题：{title}
文档内容：
{content}

抽取要求：
1. concepts：业务概念（3~8 个）。slug 用大写驼峰英文（如 Enterprise、FinancialMetric），
   name 用中文，kind 从 entity/event/metric/document/role 中选，attributes 列出关键属性
   （slug 用 snake_case，datatype 从 string/number/percent/money/date/enum 中选）。
2. relations：概念间关系（2~5 条）。kind 从 ownership/compositional/temporal/causal_hypothesis/dependency/generic 中选；
   business 传导假设必须用 causal_hypothesis。domain/range 用概念的 slug。
3. rules：文档中明确的业务规则（0~4 条）。when 是条件树（{{"attr": "属性slug", "op": ">", "value": 数字}}，
   支持 all/any/not 嵌套），then 含 level（HIGH/MEDIUM/LOW）和 action。
4. terms：概念的重要别名或口径说明（0~6 条）。

只输出 JSON（不要其他文字）：
{{
  "concepts": [{{"slug": "...", "name": "...", "kind": "...", "description": "...",
                 "attributes": [{{"slug": "...", "name": "...", "datatype": "...", "unit": "..."}}]}}],
  "relations": [{{"slug": "...", "name": "...", "kind": "...", "domain": "...", "range": "...", "confidence": 0.6}}],
  "rules": [{{"slug": "...", "code": "...", "name": "...", "when": {{...}}, "then": {{...}}}}],
  "terms": [{{"concept": "...", "term": "...", "kind": "alias", "scope_note": "..."}}]
}}"""

MAX_CONTENT_CHARS = 6000


@dataclass
class ExtractionReport:
    ontology_id: int
    version_id: int
    created: dict[str, list[str]] = field(default_factory=dict)  # kind → slugs
    skipped: list[dict[str, Any]] = field(default_factory=list)  # {kind, name, reason}
    evidence_ids: list[int] = field(default_factory=list)
    model: str = ""
    usage: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ontology_id": self.ontology_id,
            "version_id": self.version_id,
            "created": self.created,
            "skipped": self.skipped,
            "evidence_count": len(self.evidence_ids),
            "model": self.model,
            "usage": self.usage,
        }


def extract_from_document(
    db: Session,
    gateway: LLMGateway,
    document_id: int,
    *,
    ontology_id: int | None = None,
    created_by: str | None = "extractor",
) -> ExtractionReport:
    """从已入库文档抽取本体候选到新 draft 版本。ontology_id 缺省时新建本体。"""
    doc = db.get(Document, document_id)
    if not doc:
        raise OntologyError("document not found", status=404)
    if not doc.text:
        raise OntologyError("document has no extracted text", status=422)

    content = doc.text[:MAX_CONTENT_CHARS]
    result = gateway.chat(
        [{"role": "user", "content": EXTRACTION_PROMPT.format(title=doc.title or doc.filename, content=content)}],
        task="extraction",
        json_mode=True,
        temperature=0.1,
        db=db,
    )
    data = _safe_json(result.content)
    if data is None:
        raise OntologyError("model returned unparseable extraction result", status=502)

    report = ExtractionReport(
        ontology_id=0,
        version_id=0,
        model=result.model,
        usage={"prompt": result.prompt_tokens, "completion": result.completion_tokens},
    )

    # 本体：指定复用，否则按文档新建
    if ontology_id:
        ont = svc.get_ontology(db, ontology_id)
        if not ont:
            raise OntologyError("ontology not found", status=404)
        report.ontology_id = ont.id
        draft = _get_or_create_draft(db, ont, created_by)
    else:
        base_slug = _slugify(doc.title or doc.filename) or f"doc{document_id}"
        ont = svc.create_ontology(
            db,
            name=f"{doc.title or doc.filename} 本体",
            slug=base_slug,
            description=f"从文档自动抽取（{result.model}）",
            domain=None,
            created_by=created_by,
        )
        report.ontology_id = ont.id
        draft = db.query(svc.OntologyVersion).filter(svc.OntologyVersion.ontology_id == ont.id).one()

    report.version_id = draft.id
    slug_seen: set[str] = set()

    # ---- 概念（含属性、术语挂靠点）----
    concept_ids: dict[str, int] = {}
    for c in data.get("concepts") or []:
        slug = str(c.get("slug") or "").strip()
        name = str(c.get("name") or "").strip()
        if not slug or not name or slug in slug_seen:
            report.skipped.append({"kind": "concept", "name": name or slug, "reason": "missing/duplicate slug"})
            continue
        ev = svc.create_evidence(
            db,
            {
                "version_id": draft.id,
                "document_id": doc.id,
                "page_number": None,
                "source_text": (c.get("description") or name)[:500],
                "extraction_method": "llm",
                "confidence": 0.6,
            },
        )
        report.evidence_ids.append(ev.id)
        try:
            created = svc.create_concept(
                db,
                draft.id,
                {
                    "slug": slug,
                    "name": name,
                    "kind": c.get("kind") or "entity",
                    "description": c.get("description"),
                    "evidence_id": ev.id,
                },
            )
        except OntologyError as e:
            report.skipped.append({"kind": "concept", "name": name, "reason": str(e)})
            continue
        slug_seen.add(slug)
        concept_ids[slug] = created.id
        report.created.setdefault("concepts", []).append(slug)
        for a in c.get("attributes") or []:
            try:
                svc.add_attribute(
                    db,
                    draft.id,
                    created.id,
                    {
                        "slug": str(a.get("slug") or "").strip(),
                        "name": str(a.get("name") or a.get("slug") or ""),
                        "datatype": a.get("datatype") or "string",
                        "unit": a.get("unit"),
                    },
                )
            except OntologyError as e:
                report.skipped.append({"kind": "attribute", "name": a.get("slug"), "reason": str(e)})

    # ---- 关系 ----
    for r in data.get("relations") or []:
        slug = str(r.get("slug") or "").strip()
        if not slug or slug in slug_seen:
            report.skipped.append({"kind": "relation", "name": r.get("name"), "reason": "missing/duplicate slug"})
            continue
        ev = svc.create_evidence(
            db,
            {
                "version_id": draft.id,
                "document_id": doc.id,
                "source_text": f"{r.get('domain')} -{r.get('kind', 'generic')}-> {r.get('range')}",
                "extraction_method": "llm",
                "confidence": r.get("confidence"),
            },
        )
        report.evidence_ids.append(ev.id)
        try:
            svc.create_relation(
                db,
                draft.id,
                {
                    "slug": slug,
                    "name": r.get("name") or slug,
                    "kind": r.get("kind") or "generic",
                    "domain_id": concept_ids.get(r.get("domain")),
                    "range_id": concept_ids.get(r.get("range")),
                    "confidence": r.get("confidence"),
                    "evidence_id": ev.id,
                },
            )
        except OntologyError as e:
            report.skipped.append({"kind": "relation", "name": slug, "reason": str(e)})
            continue
        slug_seen.add(slug)
        report.created.setdefault("relations", []).append(slug)

    # ---- 规则 ----
    for r in data.get("rules") or []:
        slug = str(r.get("slug") or "").strip()
        if not slug or slug in slug_seen:
            report.skipped.append({"kind": "rule", "name": r.get("name"), "reason": "missing/duplicate slug"})
            continue
        ev = svc.create_evidence(
            db,
            {
                "version_id": draft.id,
                "document_id": doc.id,
                "source_text": json.dumps(r.get("when") or {}, ensure_ascii=False)[:500],
                "extraction_method": "llm",
                "confidence": 0.55,
            },
        )
        report.evidence_ids.append(ev.id)
        try:
            svc.create_rule(
                db,
                draft.id,
                {
                    "slug": slug,
                    "code": str(r.get("code") or slug).upper(),
                    "name": r.get("name") or slug,
                    "when": r.get("when") or {},
                    "then": r.get("then") or {},
                    "evidence_id": ev.id,
                },
            )
        except OntologyError as e:
            report.skipped.append({"kind": "rule", "name": slug, "reason": str(e)})
            continue
        slug_seen.add(slug)
        report.created.setdefault("rules", []).append(slug)

    # ---- 术语 ----
    for t in data.get("terms") or []:
        cid = concept_ids.get(t.get("concept"))
        if not cid or not t.get("term"):
            report.skipped.append({"kind": "term", "name": t.get("term"), "reason": "unknown concept or empty term"})
            continue
        try:
            svc.add_term(
                db,
                draft.id,
                cid,
                {"term": t["term"], "kind": t.get("kind") or "alias", "scope_note": t.get("scope_note")},
            )
            report.created.setdefault("terms", []).append(t["term"])
        except OntologyError as e:
            report.skipped.append({"kind": "term", "name": t.get("term"), "reason": str(e)})

    db.commit()
    return report


def _get_or_create_draft(db: Session, ont, created_by: str | None):
    existing = (
        db.query(svc.OntologyVersion)
        .filter(svc.OntologyVersion.ontology_id == ont.id, svc.OntologyVersion.status == "draft")
        .first()
    )
    if existing:
        return existing
    try:
        return svc.derive_version(db, ont.id, notes="AI 抽取", created_by=created_by)
    except OntologyError as e:
        if "没有可派生" in str(e):  # 连 published 都没有 → 用第一个 draft 结构？
            raise OntologyError("该本体既无 published 版本也无 draft；请先手动建模一版", status=409) from e
        raise


def _safe_json(text: str) -> dict | None:
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        try:  # 容忍 ```json 围栏
            stripped = text.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
            return json.loads(stripped)
        except (ValueError, TypeError):
            return None


def _slugify(name: str) -> str:
    import re

    m = re.search(r"[A-Za-z][A-Za-z0-9_]+", name)
    return (m.group(0) if m else "").lower()
