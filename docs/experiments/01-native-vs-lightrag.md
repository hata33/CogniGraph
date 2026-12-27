# 实验 01 · 传统 RAG 与 LightRAG 检索对照

> V0.8 实验 A。运行器：`backend/examples/enterprise_risk/scripts/run_experiments.py --exp a`。
> 真实数据：`results/experiment_a.json`（2026-12-27 生成，可复现）。

## 1. 实验设计

- **数据集**：enterprise-risk-60（60 题六类，虚构晨曦控股语料，答案机器可溯）
- **被测方案**：native 四方案（bm25 / vector / hybrid / hybrid+确定性 rerank）+ LightRAG 五模式（naive / local / global / hybrid / mix）
- **评估**：contains（all_required=False，期望证据文本片段在召回内容中的命中比例，ratio≥0.5 通过）——纯检索对照，不涉生成
- **环境**：无模型密钥；HashingEmbedder（dim=256，ADR-011 baseline）

## 2. 结果

| 方案 | 状态 | pass_rate | 均分 | p50 | p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| A1 native-bm25 | ok | **0.2500** | 0.2500 | 2ms | 3ms |
| A2 native-vector | ok | 0.2333 | 0.2333 | 2ms | 3ms |
| A3 native-hybrid | ok | **0.2500** | 0.2500 | 2ms | 3ms |
| A4 native-hybrid-rerank | ok | 0.2000 | 0.2000 | 2ms | 3ms |
| A5-A9 lightrag 全部 | skipped | — | — | — | — |

LightRAG 五方案 skipped 原因：local/global/hybrid/mix 查询前的关键词抽取与构建期实体抽取都需要 LLM——**无密钥环境如实记录，不填虚构数值**。

per_tag 关键数据（完整见 JSON）：
- 直接事实查询：bm25/hybrid 0.8，vector 0.7（精确词主场的预期信号）
- 无答案类：全方案接近 0（拒答题在检索实验中不产生证据命中，需问答实验单独评估——见 modules/09 §6）
- 同义改写/多跳类：Hashing 嵌入区分度不足，向量路贡献弱（hybrid≈bm25 的原因）

## 3. 解读（受 baseline 限制，方向性结论）

1. **hybrid 未显著超过 bm25（0.2500 vs 0.2500）**：HashingEmbedder 全 +1 设计区分度有限（ADR-011 已知），真 embedding（DASHSCOPE_API_KEY）下预期 vector/hybrid 拉开——**这是待密钥重跑验证的假设，不是结论**。
2. **确定性 rerank 降分（0.2000 < 0.2500）**：短语加分 + 长度惩罚对财报表格类文档判据偏严，把长表格里的正确证据排后了。改进方向：表格类文档跳过长度惩罚，或换 API reranker 对照。
3. **native 检索延迟 2-3ms**：万级以下 chunk 纯 Python 足够（ADR-010 的事实支撑）。
4. **分数量纲不可比声明**：native 是 RRF 融合分、LightRAG 是内部权重——本实验可比的是内容命中与延迟，不是分数。

## 4. 待办（需密钥环境）

- [ ] 重跑 native 四方案（真 embedding：预期 vector/hybrid 变化）
- [ ] 构建 risk-graph 索引后重跑 LightRAG 五方案（重点看多跳类 per_tag）
- [ ] 增补成本列：构建耗时/费用、查询 LLM token（关键词抽取税）
- [ ] reranker 三态对照（确定性 / API / 关闭）
