# 企业投资风险演示数据（完全虚构）

> CogniGraph 评估数据集的配套语料。**全部企业、人物、数字、制度均为虚构**，
> 任何与真实企业的相似性纯属巧合。数据围绕企业投资、财务风险、股权关系、
> 担保关系与企业制度五类主题构造，用于检索与评估链路的可复现实验。

## 目录

- `documents/` 12 份虚构业务文档（Markdown 纯文本，可直接 `/api/documents/text` 导入）
- `datasets/eval_questions.jsonl` 60 条评估问题（6 类 × 10 条）
- `ontology/enterprise_risk.json` 配套本体定义（实验 C 用）
- `scripts/import_documents.py` 文档导入脚本（走 ingest 管线 + 双索引）
- `scripts/validate_dataset.py` 数据集校验脚本（答案-文档一致性、字段完备性）
- `scripts/run_experiments.py` 实验 A/B/C 运行器

## 使用

```bash
cd backend
# 1. 导入文档（native + lightrag 双索引；无模型密钥时图谱构建失败可后补）
uv run python -m examples.enterprise_risk.scripts.import_documents

# 2. 校验数据集
uv run python -m examples.enterprise_risk.scripts.validate_dataset

# 3. 导入评估数据集（JSONL → /api/eval/datasets）
#    run_experiments.py 内置；或手工 POST
```

## 稳定业务标识

文档与问题引用的企业用稳定 slug（`chenxi-holding`、`chenxi-solar` 等），
不依赖某次运行生成的数据库自增 ID；`expected_document_ids` 在导入时由
filename 映射解析（见 run_experiments.py 的 `_resolve_doc_ids`）。
