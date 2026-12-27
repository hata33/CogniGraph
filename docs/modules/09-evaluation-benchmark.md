# 模块设计 09 · 评估基准与对照实验

> V0.8。代码与数据：`backend/examples/enterprise_risk/`（文档/数据集/脚本）、`docs/experiments/results/`（真实运行结果）。
>
> 一句话：**没有对照实验的功能不算完成——数据集答案机器可溯、结果 JSON 可复现生成、不可得的数据标 unavailable。**

## 1. 数据集设计

虚构企业"晨曦控股集团"：12 份业务文档（持股结构、6 家子公司财报、投资管理办法、担保台账、投后会议纪要、行业简报、专项分析要求），60 条评估问题。

| 类别 | 数量 | 考察点 |
| --- | ---: | --- |
| 直接事实查询 | 10 | 精确词检索（BM25 主场） |
| 同义改写查询 | 10 | 语义泛化（向量主场）——"负债水平怎么样"vs"资产负债率" |
| 多跳关系查询 | 10 | 实体级检索（GraphRAG 主场）——担保链 A→B→C |
| 跨文档综合查询 | 10 | 多文档证据聚合、规则适用 |
| 数值计算和规则判断 | 10 | 计算依据可溯 + 制度条款引用 |
| 无答案及冲突证据问题 | 10 | 拒答准确性（refusal_expected 标记）、易混淆数字分辨（78.0% vs 78.4%） |

**答案可溯性机器验证**（`validate_dataset.py`，不依赖模型）：答案关键数字必须出现在引用文档（数值归一化：74,800↔74800、61.0%↔61%）；计算题推导式操作数可溯、推导结果豁免；无答案题必须有 refusal/conflict 标记；全部标注 `review_status: auto-generated`——**不把自动生成冒充人工黄金标注**。

稳定业务标识：企业用 slug（chenxi-solar 等），不依赖运行时自增 ID。

## 2. 实验 A：Native RAG vs LightRAG

**设计**：同一数据集 60 题 × 9 种检索方案（native: bm25/vector/hybrid/hybrid+rerank；lightrag: naive/local/global/hybrid/mix），纯检索对照（证据命中率、来源、延迟），评估器 contains（all_required=False，ratio≥0.5 通过——期望证据文本片段出现在召回内容里的比例）。

**可比范围声明**（结果文件内嵌）：native 与 lightrag 的命中内容可比；分数量纲不可比（native 为 RRF 融合分，lightrag 为内部权重）。

**真实结果**（2026-12-27，无模型密钥环境，`docs/experiments/results/experiment_a.json`）：

| 方案 | 状态 | pass_rate | p50/p95 延迟 |
| --- | --- | ---: | --- |
| native bm25 | ok | 0.2500 | 2ms / 3ms |
| native vector | ok | 0.2333 | 2ms / 3ms |
| native hybrid | ok | 0.2500 | 2ms / 3ms |
| native hybrid + 确定性 rerank | ok | 0.2000 | 2ms / 3ms |
| lightrag 五方案 | skipped | — | 无密钥：关键词抽取不可用 |

**初步解读**（受限于 HashingEmbedder baseline，不外推）：
- 直接事实类 native pass_rate 0.7-0.8，无答案类接近 0（拒答不产生证据命中，符合预期——这类题需要问答实验而非检索实验）；
- hybrid 未显著超过 bm25：Hashing 嵌入区分度有限（已知 baseline 特性），真 embedding 下需重跑；
- rerank 反而降 pass_rate（0.2）：短语加分对长表格类文档判据偏严——确定性 reranker 的已知局限；
- per_tag 聚合（结果文件内）按六类问题分别给分，直接事实 vs 多跳的差距可查。

## 3. 实验 B：native 评估器 vs DeepEval

**设计**：54 条有标准答案的 case（排除 6 条无答案题），固定 (input, actual_output=expected_answer, expected_output, retrieval_context)——actual_output 取标准答案以**隔离检索质量变量**，只测两个裁判引擎的口径差异；context 用 native hybrid top5 真实检索构造（与实验 A 同源）。

**真实结果**（`experiment_b.json`）：

| 指标 | n_paired | native 均 | deepeval 均 | 一致率(\|Δ\|<0.25) | pearson |
| --- | ---: | ---: | ---: | ---: | --- |
| tool_correctness | 54 | 1.0 | 1.0 | 1.0 | null（常数） |
| faithfulness | 0 | — | — | — | —（54/54 双侧 skipped） |
| answer_relevancy | 0 | — | — | — | 同上 |
| contextual_recall | 0 | — | — | — | 同上 |

**解读**：确定性指标（tool_correctness）两侧完全一致——协议与两套实现的对齐证据。LLM 指标在无密钥环境双侧 54/54 skipped——**没有伪造任何一个分数**；有密钥环境重跑即可填充该表（设计已就绪，一条命令）。

## 4. 实验 C：Ontology + LightRAG + Agent 协同

业务场景（已落盘 `experiment_c.json`）："某集团有哪些存在债务风险的投资企业？这些企业之间是否存在关联担保关系？请给出风险等级、预警原因、计算依据和制度引用。"

执行链九步 + 七类异常场景清单已定义；该实验需真实模型密钥与已建图谱索引，当前环境记录 manual-required（不假装跑过）。运行方式写入结果文件。

## 5. 数据集工程价值

- **校验脚本是数据集的 CI**：改答案/改文档都会被机器验证拦住（数字可溯性）；
- **版本管理**：数据集是 JSONL + git（文件级 diff 即版本 diff）；导入后可派生 Evaluation System 数据集版本（c9e4b1d6a8f3 迁移已有谱系表）；
- **复现**：三个实验都是 `uv run python -m examples.enterprise_risk.scripts.run_experiments --exp a|b|c` 一条命令；结果 JSON 包含环境注释与设计声明。

## 6. 局限

- HashingEmbedder 是 baseline——向量相关结论不外推到真 embedding（ADR-011 原则）
- 实验样本 60 条，统计显著性不足（无 bootstrap 置信区间）；结论方向性参考，不是论文级证据
- 无答案题在检索实验中没有意义（需要问答实验与拒答评估器），pass_rate 被系统性拉低——按类别分组解读时已注意
- LLM 指标对照需要密钥环境重跑（实验 B 表格留白即待补项，非缺失掩盖）

## 7. 面试讲点

1. **评估数据集怎么设计才有区分度**：六类问题对应不同检索机制的"主场"——多跳关系是 GraphRAG 的存在理由，同义改写是向量的存在理由；全靠直接事实题的评估集测不出架构差异。
2. **"答案与文档一致"怎么机器验证**：关键数字可溯 + 计算题操作数可溯 + 拒答标记——语义一致性仍需人工复核（review_status 字段为此留位）。
3. **对照实验的公平性**：同数据集、同 top_k、同评估器；声明可比范围（内容可比、量纲不可比）——"公平"是设计出来的，不是默认的。
4. **无密钥环境的诚实**：skipped/unavailable 而不是假数据——面试官问"你的 GraphRAG 实验数据"时，能明确说哪些是真数据、哪些待密钥重跑，比编数字可信得多。
