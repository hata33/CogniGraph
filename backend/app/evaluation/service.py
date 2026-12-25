"""评估服务：数据集 / 实验 CRUD、运行实验、多实验对比。

内置示例数据集生成器（合成 RAG 评测集）：从当前索引取 chunk，每个 chunk 生成
一个「用其中关键词查询、期望命中该 chunk」的 case——不是真评测集，而是跑通链路的冒烟集。
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from app.evaluation.models import EvaluationDataset, EvaluationExperiment
from app.evaluation.runner import compare_experiments, run_experiment
from app.evaluation.schemas import Case, Dataset, ExperimentConfig, ExperimentResult


class EvaluationError(Exception):
    def __init__(self, message: str, *, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------- Dataset CRUD ----------


def create_dataset(
    db: Session,
    *,
    name: str,
    kind: str = "rag",
    description: str = "",
    cases: list[dict],
    tags: list[str] | None = None,
    parent_dataset_id: str | None = None,
) -> dict:
    if not cases:
        raise EvaluationError("dataset needs at least one case")
    version = 1
    if parent_dataset_id:
        parent = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == parent_dataset_id).first()
        if not parent:
            raise EvaluationError("parent dataset not found", status=404)
        siblings = db.query(EvaluationDataset).filter(EvaluationDataset.parent_dataset_id == parent_dataset_id).count()
        version = parent.version + 1 + siblings
    d = Dataset(
        id=f"ds_{uuid.uuid4().hex[:10]}",
        name=name,
        kind=kind,
        description=description,
        cases=[Case.from_dict(c) for c in cases],
        tags=tags or [],
    )
    row = EvaluationDataset(
        dataset_id=d.id,
        name=name,
        description=description,
        kind=kind,
        data=d.to_dict(),
        case_count=len(d.cases),
        parent_dataset_id=parent_dataset_id,
        version=version,
    )
    db.add(row)
    db.commit()
    out = d.to_dict()
    out["dataset_id"] = d.id  # API 消费方统一用 dataset_id 键
    out["version"] = version
    out["parent_dataset_id"] = parent_dataset_id
    return out


def new_dataset_version(
    db: Session, dataset_id: str, *, name: str | None = None, case_mutations: dict | None = None
) -> dict:
    """从现有数据集派生新版本（cases 复制，可整体替换）。实验按 dataset_id 引用，
    旧版本的结果不受影响——这是"数据集版本管理"的核心保证。"""
    src = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == dataset_id).first()
    if not src:
        raise EvaluationError("dataset not found", status=404)
    data = dict(src.data)
    cases = case_mutations.get("cases") if case_mutations and "cases" in case_mutations else data["cases"]
    return create_dataset(
        db,
        name=name or f"{src.name} v{src.version + 1}",
        kind=src.kind,
        description=src.description,
        cases=cases,
        tags=src.data.get("tags") or [],
        parent_dataset_id=dataset_id,
    )


def dataset_lineage(db: Session, dataset_id: str) -> dict:
    """版本谱系：根 → 各版本（含 case 数与关联实验数）。"""
    row = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == dataset_id).first()
    if not row:
        raise EvaluationError("dataset not found", status=404)
    cur = row
    while cur.parent_dataset_id:
        cur = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == cur.parent_dataset_id).first()
        if not cur:
            break
    root_id = cur.dataset_id
    # 收集全部后代（任意深度）：全表回溯，数据集数量小
    members = [cur]
    changed = True
    while changed:
        changed = False
        for m in db.query(EvaluationDataset).all():
            if m.dataset_id in {x.dataset_id for x in members}:
                continue
            if m.parent_dataset_id in {x.dataset_id for x in members}:
                members.append(m)
                changed = True
    members.sort(key=lambda m: m.version)
    from app.evaluation.models import EvaluationExperiment

    exp_counts: dict[str, int] = {}
    for e in db.query(EvaluationExperiment).all():
        exp_counts[e.dataset_id] = exp_counts.get(e.dataset_id, 0) + 1
    return {
        "root": root_id,
        "versions": [
            {
                "dataset_id": m.dataset_id,
                "name": m.name,
                "version": m.version,
                "case_count": m.case_count,
                "experiments": exp_counts.get(m.dataset_id, 0),
            }
            for m in members
        ],
    }


def list_datasets(db: Session) -> list[dict]:
    rows = db.query(EvaluationDataset).order_by(EvaluationDataset.id).all()
    return [
        {
            "dataset_id": r.dataset_id,
            "name": r.name,
            "kind": r.kind,
            "case_count": r.case_count,
            "description": r.description,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def get_dataset(db: Session, dataset_id: str, *, with_cases: bool = True) -> dict:
    row = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == dataset_id).first()
    if not row:
        raise EvaluationError("dataset not found", status=404)
    d = dict(row.data)
    if not with_cases:
        d["cases"] = f"<{row.case_count} cases>"
    return d


def delete_dataset(db: Session, dataset_id: str) -> None:
    row = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == dataset_id).first()
    if not row:
        raise EvaluationError("dataset not found", status=404)
    db.delete(row)
    db.commit()


# ---------- Experiment ----------


def run_and_save(db: Session, dataset_id: str, config: ExperimentConfig, *, label: str = "") -> dict:
    ds_row = db.query(EvaluationDataset).filter(EvaluationDataset.dataset_id == dataset_id).first()
    if not ds_row:
        raise EvaluationError("dataset not found", status=404)
    dataset = Dataset.from_dict(dict(ds_row.data))
    result = run_experiment(db, dataset, config)
    row = EvaluationExperiment(
        experiment_id=result.experiment_id,
        dataset_id=dataset_id,
        label=label or f"{config.target_type}@{dataset_id}",
        target_type=config.target_type,
        config=config.to_dict(),
        result=result.to_dict(),
        n_cases=result.n_cases,
        pass_rate=result.pass_rate,
        mean_score=result.mean_score,
    )
    db.add(row)
    db.commit()
    return {"experiment_id": result.experiment_id, "summary": result.to_dict(with_cases=False), "label": row.label}


def list_experiments(db: Session, dataset_id: str | None = None) -> list[dict]:
    q = db.query(EvaluationExperiment).order_by(EvaluationExperiment.id.desc())
    if dataset_id:
        q = q.filter(EvaluationExperiment.dataset_id == dataset_id)
    return [
        {
            "experiment_id": r.experiment_id,
            "dataset_id": r.dataset_id,
            "label": r.label,
            "target_type": r.target_type,
            "n_cases": r.n_cases,
            "pass_rate": round(r.pass_rate, 4),
            "mean_score": round(r.mean_score, 4),
            "created_at": r.created_at.isoformat(),
        }
        for r in q.all()
    ]


def get_experiment(db: Session, experiment_id: str) -> dict:
    row = db.query(EvaluationExperiment).filter(EvaluationExperiment.experiment_id == experiment_id).first()
    if not row:
        raise EvaluationError("experiment not found", status=404)
    return {
        "experiment_id": row.experiment_id,
        "dataset_id": row.dataset_id,
        "label": row.label,
        "config": row.config,
        "result": row.result,
        "created_at": row.created_at.isoformat(),
    }


def compare(db: Session, experiment_ids: list[str], labels: list[str] | None = None) -> dict:
    if len(experiment_ids) < 2:
        raise EvaluationError("need at least 2 experiments to compare")
    results: list[ExperimentResult] = []
    for eid in experiment_ids:
        row = db.query(EvaluationExperiment).filter(EvaluationExperiment.experiment_id == eid).first()
        if not row:
            raise EvaluationError(f"experiment not found: {eid}", status=404)
        results.append(
            ExperimentResult(**{k: v for k, v in row.result.items() if k in ExperimentResult.__dataclass_fields__})
        )
    return compare_experiments(results, labels)


# ---------- 合成冒烟数据集 ----------


def synthesize_rag_dataset(db: Session, *, name: str = "synthetic-rag", n: int = 10) -> dict:
    """从当前 RAG 索引生成冒烟评测集：每个 chunk 抽一个关键词作为 query，期望命中该 chunk。

    明确性质：这是流程验证集，不是能力评测集——query 直接取自文档本身，检索不到说明索引坏了。
    """
    from app.rag.indexer import Indexer
    from app.rag.tokenizer import tokenize

    idx = Indexer(db)
    if not idx.load():
        idx.build()
    if not idx.meta:
        raise EvaluationError("no indexed chunks; build the RAG index first")

    cases: list[dict] = []
    for key, m in list(idx.meta.items())[:n]:
        toks = [t for t in tokenize(m.content) if len(t) >= 2]
        # 取文档中段的一个 bigram 作为 query（太靠前的多是标题词）
        query = toks[min(3, len(toks) - 1)] if toks else m.content[:8]
        cases.append(
            {
                "id": f"c_{key}",
                "input": query,
                "expected": [m.id],
                "tags": [m.category or "uncategorized"],
                "metadata": {"filename": m.filename, "chunk_chars": len(m.content)},
            }
        )
    return create_dataset(
        db, name=name, kind="rag", description=f"synthetic smoke set from {len(cases)} chunks", cases=cases
    )


# ---------- Human 评审 ----------


def submit_human_review(
    db: Session, experiment_id: str, case_id: str, *, passed: bool, by: str, note: str | None = None
) -> dict:
    """人工复核：覆盖某 case 的判定。human_passed 与机器判定并存，对比时两者都展示。

    写入实验结果的 case_results 对应项；聚合 pass_rate 不改动（机器口径），
    human_pass_rate 单独计算存回顶层。
    """
    row = db.query(EvaluationExperiment).filter(EvaluationExperiment.experiment_id == experiment_id).first()
    if not row:
        raise EvaluationError("experiment not found", status=404)
    result = dict(row.result)
    cases = result.get("case_results") or []
    target = next((c for c in cases if c.get("case_id") == case_id), None)
    if not target:
        raise EvaluationError(f"case not found: {case_id}", status=404)
    target["human_passed"] = passed
    target["human_by"] = by
    target["human_note"] = note
    human_n = sum(1 for c in cases if c.get("human_passed") is not None)
    human_p = sum(1 for c in cases if c.get("human_passed") is True)
    result["human_pass_rate"] = human_p / human_n if human_n else None
    result["human_reviewed"] = human_n
    row.result = result  # 整体赋值（JSON 列的 mutation 不会被追踪）
    db.commit()
    return {
        "experiment_id": experiment_id,
        "case_id": case_id,
        "human_passed": passed,
        "human_pass_rate": result.get("human_pass_rate"),
        "human_reviewed": human_n,
    }
