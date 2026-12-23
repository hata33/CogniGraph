# 04 · 核心演示（Demo）

三个高质量 Demo 比展示几十个功能更重要。每个 Demo 都要能现场稳定跑通，并有录屏备份。

## Demo 01 · 核心展示：AI 自动构建本体

**流程**：上传一份业务文档 → 自动识别概念、属性、关系、规则 → 生成本体模型 → 用户审核 → 发布。

**展示技术**：LLM Structured Output、Function Calling、Ontology、Schema Validation、Graph

**面试讲点**：

- 结构化输出如何保证符合 Schema，解析失败如何修复和重试
- 为什么要「校验 + 审核」而不是直接发布
- 本体版本如何管理，发布后如何影响下游检索和推理
- 抽取结果的评测集和准确率

## Demo 02 · AI 技术展示：本体增强的 GraphRAG

**流程**：用户提出复杂问题 → 系统同时使用向量检索、关键词检索和图谱检索 → 展示召回结果、推理路径和引用证据。

**展示技术**：Hybrid Search、Reranker、GraphRAG、Multi-hop Reasoning、Citation

**面试讲点**：

- 三路召回如何融合（RRF / 加权），Reranker 带来多少提升
- 什么类型的问题走 GraphRAG 效果明显更好（跨文档、多跳、全局总结）
- 与朴素 RAG 的对比实验数据（Recall\@K、MRR、NDCG、Faithfulness）
- 引用如何做到可点击、可定位到原文

## Demo 03 · Agent 工程展示：多 Agent 自主分析与执行

**流程**：用户提出一个复杂任务 → 多个 Agent 分工执行 → 调用 MCP 工具 → 读取知识库、查询数据库、生成分析报告 → 关键操作经过人工审批。

**展示技术**：LangGraph、Multi-Agent、MCP、Skills、Memory、Human-in-the-Loop

**面试讲点**：

- 为什么用 LangGraph 状态机而不是单个大 Prompt
- 任务如何分解、Agent 之间如何交接、冲突如何处理
- 人工审批节点如何实现（中断、持久化、恢复）
- 执行过程如何回放，失败如何重试和恢复
- 任务完成率、工具调用成功率的评测数据

## Demo 数据准备

| Demo | 需要的业务数据 |
| --- | --- |
| 01 | 若干份投资管理制度、财务制度类文档（脱敏或自拟） |
| 02 | 基于 Demo 01 生成的本体 + 对应知识库文档 |
| 03 | 若干家投资企业的结构化财务数据 + 指标口径 + 风险规则 |

演示数据统一放在 `data/demo/`，并附生成脚本，保证可复现。
