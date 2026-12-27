# 实验 02 · 自研评估器与 DeepEval 官方指标对照

> V0.8 实验 B。运行器：`--exp b`。真实数据：`results/experiment_b.json`。

## 1. 实验设计

- **样本**：54 条有标准答案的 case（60 条中排除 6 条无答案/拒答题）
- **控制变量**：固定 (input, actual_output=expected_answer, expected_output, retrieval_context)。actual_output 取标准答案——**隔离检索质量变量，只测裁判口径差异**；retrieval_context 用 native hybrid top5 真实检索构造（与实验 A 同源）
- **指标**：faithfulness / answer_relevancy / contextual_recall / tool_correctness，两侧各跑一遍（native 走注册表、deepeval 走官方 Metric——真调用非名字模拟）
- **对照统计**：成对有效样本数（双侧都出分）、均分、一致率（|Δscore|<0.25）、Pearson 相关系数

## 2. 结果（无密钥环境）

| 指标 | n_paired | native 均 | deepeval 均 | 一致率 | pearson | native skipped | deepeval skipped |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| tool_correctness | **54** | **1.0** | **1.0** | **1.0** | null* | 0 | 0 |
| faithfulness | 0 | — | — | — | — | 54 | 54 |
| answer_relevancy | 0 | — | — | — | — | 54 | 54 |
| contextual_recall | 0 | — | — | — | — | 54 | 54 |

\* 常数序列的 Pearson 无定义——统计库如实返回 null，不填 1.0 假装完美相关。

## 3. 解读

1. **tool_correctness 两侧 54/54 完全一致（1.0/1.0）**：确定性指标在两套实现（native 三维加权 vs 官方 ToolCorrectnessMetric）下给出相同判定——这是 Provider 协议对齐与两侧实现正确性的双重证据，也是实验 B 的**对照锚点**。
2. **LLM 指标 54/54 双侧 skipped**：native 的 llm_judge 路径与 deepeval 的官方指标都依赖模型密钥；两侧 skipped 计数完全相同，说明跳过逻辑一致（基础设施不可用 ≠ 评估失败）。
3. **同名指标方法学差异已记录**（modules/07 映射表）：native answer_relevancy 是 statement-verdict，官方是反向问题生成 + embedding——有密钥重跑后分数分布不同是**预期结果**，Pearson 衡量的是排序一致性而非数值相等。

## 4. 有密钥环境待补（设计已就绪）

- [ ] 四指标的 n_paired / 均分 / 一致率 / Pearson 完整表格
- [ ] 违反直觉样本分析（两侧判定相反的 case 逐条人工复核）
- [ ] 重复评估稳定性（同 case 跑 3 次的分数方差，judge 温度已锁 0）
- [ ] 与人工判断的一致性（Evaluation Lab human review 通道已有）
- [ ] token 成本对照（native QAG 3-4 次调用 vs 官方指标调用次数）

## 5. 方法论备注

- 样本 54 条，相关性结论需要更大样本（建议 ≥200）才稳定——本实验的首要产出是**管道验证**（同输入双引擎出同结构结果），统计结论留给密钥环境的大样本重跑。
- Judge 偏差缓解：温度 0、json_mode、Gateway 统一路由；位置/长度偏差未系统校正（局限，如实记录）。
