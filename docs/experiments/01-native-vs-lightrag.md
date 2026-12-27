# 实验 01 · 传统 RAG 与 LightRAG 检索对照

> V0.8 实验 A，V0.9.1 评估协议 v2 修复后重跑。运行器：`backend/examples/enterprise_risk/scripts/run_experiments.py --exp a`。
> 真实数据：`results/experiment_a.json`（v2，2026-12-27）；`results/experiment_a_v1_baseline.json`（v1 已废弃，仅存档）。

## 0. V0.9.1 评估协议修复（重要）

v1 协议（contains @ expected_answer）存在证据来源混淆缺陷：检索内容只要包含答案字符串（如 "65%"）就算命中——**错误企业的相同数值也会命中**。v2 改为证据级评估：

- `document_recall`：期望文档 slug 出现在检索来源中（native 专属，1.0=全部命中）
- `evidence_recall`：期望证据的**数字+邻近实体共现片段**命中 ≥50%（数字脱离实体不命中）
- 无答案题（6 道）剔出检索实验——拒答能力需问答级实验单独评估，留在集里只会拉低 pass_rate 且无信息量

负样本回归锁定：错误企业的相同数值不命中（`test_eval_correctness.py`）。

## 1. 实验设计

- **数据集**：enterprise-risk-54（60 题剔 6 道无答案题）
- **被测方案**：native 四方案 + LightRAG 五模式（纯检索对照）
- **四态口径**：valid_pass_rate = passed/(passed+failed)；eval_coverage = 有效评估/总数；lightrag 方案无密钥如实 skipped

## 2. 结果（v2，HashingEmbedder baseline）

| 方案 | 状态 | valid_pass_rate | eval_coverage | passed/failed | p50/p95 |
| --- | --- | ---: | ---: | --- | ---: |
| A1 native-bm25 | ok | **0.5000** | 100% | 27/27 | 2ms/3ms |
| A2 native-vector | ok | 0.4444 | 100% | 24/30 | 2ms/3ms |
| A3 native-hybrid | ok | 0.4444 | 100% | 24/30 | 2ms/3ms |
| A4 native-hybrid-rerank | ok | 0.2963 | 100% | 16/38 | 2ms/3ms |
| A5-A9 lightrag | skipped | — | — | — | 无密钥（关键词抽取需 LLM） |

per_evaluator 拆分（结果 JSON 内）：document_recall 显著高于 evidence_recall——文档级召回容易、证据级（数字+实体共现）严格得多，两个指标分开读才能定位"找到了文档但没找到那段证据"的失败模式。

## 3. 解读（受 baseline 限制，方向性结论）

1. **v2 分数比 v1 低是判据变严，不是系统变差**：v1 的 0.25 是答案字符串命中；v2 的 0.5 是"期望文档全部召回"的通过口径，两代数据不可直接比较（这正是废弃 v1 的原因）。
2. **bm25 0.50 > hybrid 0.44**：Hashing 嵌入在 evidence_recall 的严格判据下贡献为负（噪声片段带偏排序）——比 v1 更清晰的信号：真 embedding 是验证 hybrid 假设的前提。
3. **rerank 0.2963 仍最差且差距扩大**：确定性 reranker 的长度惩罚把含关键证据的表格 chunk 排后——v1 结论在更严判据下得到确认。
4. LightRAG 五方案仍待密钥环境（构建与查询都需 LLM）。

## 4. 待办（需密钥环境）

- [ ] 真 embedding 重跑 native 四方案（hybrid 假设验证的前提）
- [ ] 构建 risk-graph 后重跑 LightRAG 五方案（多跳类 per_tag 是 GraphRAG 主场验证点）
- [ ] rag_qa 问答实验：对生成答案做 faithfulness/contextual_recall（V0.9.1 新增 Target）
- [ ] 成本列：构建/查询 LLM token、embedding 调用次数
