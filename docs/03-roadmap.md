# 03 · 实施计划

起点：2026 年 12 月下旬。目标：约 12～14 周完成一个有完整演示能力的版本，用于 2027 年春季招聘面试。

**核心原则：每个阶段都要有可运行成果，不能前面两个月一直写架构文档，最后才开始开发。**

## 阶段总览

| 阶段 | 周次 | 内容 | 阶段交付 |
| --- | --- | --- | --- |
| 1 | 第 1～2 周 | 项目架构和 AI 基础设施 | 项目骨架 |
| 2 | 第 3～4 周 | 本体建模系统 | Ontology Studio |
| 3 | 第 5～6 周 | 高级 RAG | RAG Engine |
| 4 | 第 7～9 周 | Agent Runtime | Agent Studio |
| 5 | 第 10～11 周 | 推理和评测 | Evaluation Center |
| 6 | 第 12～14 周 | 产品打磨和面试准备 | 可展示的完整项目 |

## 阶段 1 · 项目架构和 AI 基础设施（第 1～2 周）

- 搭建前后端工程
- 接入 DeepSeek、Qwen
- 实现 LLM Gateway
- 实现文档上传与解析
- 完成基础数据库设计

交付：项目骨架

## 阶段 2 · 本体建模系统（第 3～4 周）

- 本体概念、属性、关系模型
- AI 自动抽取概念和关系
- 本体编辑器
- 语义映射
- 规则与约束校验
- 本体版本管理

交付：Ontology Studio

## 阶段 3 · 高级 RAG（第 5～6 周）

- Embedding
- BM25 + Vector 混合检索
- Reranker
- GraphRAG
- Query Rewrite
- 引用溯源

交付：RAG Engine

## 阶段 4 · Agent Runtime（第 7～9 周）

- LangGraph
- Agent Planning
- MCP Server
- Skills
- Memory
- 多 Agent 协作
- 人工审批节点

交付：Agent Studio

## 阶段 5 · 推理和评测（第 10～11 周）

- 本体约束推理
- 风险传播分析
- RAG 自动评测
- Agent 任务评测
- Langfuse 全链路追踪
- 失败任务回放

交付：Evaluation Center

## 阶段 6 · 产品打磨和面试准备（第 12～14 周）

- Docker 一键部署
- 编写技术架构文档
- 编写核心模块设计文档
- 制作完整 Demo 视频
- 整理技术难点和性能测试
- 准备项目介绍及面试问题

交付：可展示的完整项目

## 阶段完成标准

每个阶段合并到 `main` 之前应满足：

1. 功能可在本地通过 Docker Compose 一键启动并演示
2. 有对应的模块设计文档（放在 `docs/modules/`）
3. 关键路径有自动化测试或评测数据
4. 三个核心 Demo 中依赖该阶段的部分可以跑通
