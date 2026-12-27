# 实验 A · 检索协议 v3

嵌入模型 hashing-256。题集 enterprise-risk-54，其中 9 题使用结构化事实。另有 6 道拒答题留给问答评估。

| 方案 | 状态 | 有效通过率 | 覆盖率 | 文档召回均值 | 证据召回均值 | P50 / P95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A1-native-bm25 | ok | 62.96% | 100.00% | 90.12% | 71.30% | 2 / 3 |
| A2-native-vector | ok | 44.44% | 100.00% | 71.91% | 58.33% | 2 / 3 |
| A3-native-hybrid | ok | 51.85% | 100.00% | 80.86% | 64.81% | 2 / 3 |
| A4-native-hybrid-rerank | ok | 37.04% | 100.00% | 59.88% | 44.75% | 2 / 3 |
| A5-lightrag-naive | skipped | — | — | — | — | — |
| A6-lightrag-local | skipped | — | — | — | — | — |
| A7-lightrag-global | skipped | — | — | — | — | — |
| A8-lightrag-hybrid | skipped | — | — | — | — | — |
| A9-lightrag-mix | skipped | — | — | — | — | — |

股权和担保重点题按来源校验每条标注事实，其余题按标注摘录匹配，不能识别所有同义改写。
Native 同时要求命中期望文档，LightRAG 仅评估证据。跨引擎不按整体通过率排名。
跳过和错误原因见[汇总](results/experiment_a_v3.json)，逐题来源与评分见[明细](results/experiment_a_v3_cases.jsonl)。
