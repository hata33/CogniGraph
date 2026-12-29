# 面试准备 02-08 · 专题索引

> 02-08 七个专题的完整内容已分布在模块设计文档与面试题集中，本页是导航。
> 面试题集（[09](09-interview-questions.md)）按主题编号可直接定位。

| 专题 | 核心内容在哪 | 对应面试题 |
| --- | --- | --- |
| 02 Agent Runtime | [modules/03](../modules/03-agent-runtime.md)（状态机/批次/Checkpoint/HITL） | A1-A10 |
| 03 Context Engineering | [modules/03 §4.5](../modules/03-agent-runtime.md)（预算/压缩/Inspector） | B11-B15 |
| 04 RAG 与 GraphRAG | [modules/04](../modules/04-rag.md) + [modules/06](../modules/06-lightrag-integration.md) + [modules/08](../modules/08-unified-retrieval.md) | C16-C25 |
| 05 Ontology | [modules/02](../modules/02-ontology.md)（三类知识/规则引擎/版本不可变） | D26-D30 |
| 06 Evaluation | [modules/05](../modules/05-evaluation.md) + [modules/07](../modules/07-deepeval-integration.md) + [modules/09](../modules/09-evaluation-benchmark.md) | E31-E40 |
| 07 Observability | modules/03 §2.3（事件模型/seq/parent/回放）+ 题解内嵌 | F41、F45-F47 |
| 08 工程挑战 | [11-v08-iteration.md](../11-v08-iteration.md) §2-§3（基线缺陷根因与修复设计）+ [experiments/](../experiments/) | F42-F44、G50 |

**为什么合并**：每个专题的"设计为什么/取舍/局限"在模块文档里已按 15 项模板写全（modules/06-09 为 V0.8 新增四篇）；面试题集补了"基础→深入→实现→追问"四层。分开写两份长文会同步漂移——单一事实来源原则。
