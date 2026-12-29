"""导入虚构企业风险文档：走真实 ingest 管线（解析→切分→入库），按 index_mode 建索引。

用法：
    cd backend
    uv run python -m examples.enterprise_risk.scripts.import_documents --index-mode dual
    uv run python -m examples.enterprise_risk.scripts.import_documents --index-mode native --graph-index risk-graph
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DOCS_DIR = Path(__file__).resolve().parents[1] / "documents"


def main() -> int:
    parser = argparse.ArgumentParser(description="导入企业风险演示文档")
    parser.add_argument("--index-mode", choices=["native", "lightrag", "dual"], default="native")
    parser.add_argument("--graph-index", default="risk-graph", help="LightRAG 索引名")
    parser.add_argument("--native-index", default="default", help="自研 RAG 索引名")
    parser.add_argument("--rebuild", action="store_true", help="强制重建 native 索引")
    args = parser.parse_args()

    from app.core.db import SessionLocal
    from app.documents.service import ingest, list_documents
    from app.llm.gateway import LLMGateway
    from app.rag.graph_index import attach_documents, build_graph_index, ensure_graph_index
    from app.rag.service import ensure_index

    db = SessionLocal()
    gw = LLMGateway()
    try:
        existing = {d.filename for d in list_documents(db)}
        imported: list[int] = []
        skipped = 0
        for path in sorted(DOCS_DIR.glob("*.md")):
            if path.name in existing:
                skipped += 1
                row = next(d for d in list_documents(db) if d.filename == path.name)
                imported.append(row.id)
                continue
            doc = ingest(db, gw, path.read_bytes(), path.name)
            imported.append(doc.id)
            print(f"  ingested {path.name} (doc_id={doc.id}, status={doc.status})")

        print(f"documents: {len(imported)} total, {skipped} skipped (already present)")

        if args.index_mode in ("native", "dual"):
            stats = ensure_index(db, args.native_index, force=args.rebuild)
            print(f"native index [{args.native_index}]: {stats}")

        if args.index_mode in ("lightrag", "dual"):
            ensure_graph_index(db, args.graph_index)
            attach_documents(db, args.graph_index, imported)
            result = build_graph_index(db, args.graph_index)
            print(f"graph index [{args.graph_index}]: {result}")

        print("done.")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
