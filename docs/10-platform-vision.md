# 10 · 平台定位：知识增强型智能体工程与评估平台

> **本文是 CogniGraph 的最高优先级定位（2026-12-24 起）。** 与 [08-positioning.md](08-positioning.md)、[09-prd.md](09-prd.md) 及更早文档冲突时，以本文为准。08 保留为演进记录，其技术内容（三类知识分表、Capability、规则引擎）继续有效，但服务对象从「本体驱动的平台」变为「Agent Runtime 的知识来源」。

## 1. 一句话定位

**CogniGraph — Knowledge-Enhanced Agent Engineering Platform**

面向 Agent 工程师、AI 应用开发者、FDE，提供从环境理解、知识构建、上下文管理、智能体执行到效果评估的完整工程能力。

项目重点回答一个问题：

> **当一个 Agent 进入陌生的业务环境时，如何让它以更低的成本理解环境、获取知识、选择工具、完成任务，并持续验证和优化执行效果？**

业务场景可以替换，底层技术能力可以复用。

## 2. 与 08 定位的关系：为什么调整

| 维度 | 08（本体驱动） | 10（本文） | 调整理由 |
| --- | --- | --- | --- |
| 核心问题 | AI 如何受企业知识约束可靠执行 | Agent 进入陌生环境如何低成本理解与执行 | 目标岗位是高级 AI 应用 / Agent 工程师，面试核心考察 Runtime 与 Context |
| 第一主线 | Ontology | **Agent Runtime** | Ontology 是知识来源之一，不是平台主角 |
| 评估 | Evaluation Center 是子系统 | **独立评估系统** | 可观测回答"发生了什么"，评估回答"做得怎么样"，是两种工程能力 |
| 业务领域 | 投资企业风险管理为首个领域插件 | 领域可替换 | 平台能力必须与领域解耦，才能证明"可复用" |

**保留什么**：三类知识分表、Evidence 可追溯、Capability、规则引擎、版本不可变——这些是 Ontology Engine 的核心资产，已经实现（阶段 2 后端）。

**改变什么**：Ontology 从「平台核心」变为「Context Engine 的知识来源」；Agent Runtime 从「用 LangGraph」变为「自研轻量 Runtime + LangGraph 对照」；评估从「Ragas 指标看板」变为「可独立运行的实验系统」。

## 3. 六大核心技术引擎

| 引擎 | 投入 | 回答的问题 | 主要产出 |
| --- | ---: | --- | --- |
| Agent Runtime | 25% | Agent 如何运行、如何保证可靠 | 自研 Runtime（Loop / State / Checkpoint / Guard） |
| Context Engineering | 20% | 每次模型调用时，模型究竟看到了什么 | 上下文规划器 + Context Inspector |
| RAG Engine | 15% | 如何从环境中获取正确的证据 | 混合检索 + 自研 RRF / 策略路由 |
| Ontology Engine | 15% | 如何统一业务语义、辅助工具选择 | 语义模型 + Agent 语义增强 |
| Observability | 10% | 运行过程中发生了什么 | Trace / Span / Snapshot / Replay |
| Evaluation System | 15% | 如何证明优化有效 | 数据集 / 评估器 / 实验对比 / 错误归因 |

**冻结这六个方向，不再增加新的大型模块。**

## 4. 总体架构

```mermaid
flowchart TB
    A["开发者工作台 / SDK / API"] --> B["Agent Runtime"]
    B --> C["Context Engine"]
    C --> D["RAG Engine"]
    C --> E["Ontology Engine"]
    C --> F["Memory"]
    C --> G["Tools / MCP / Skills"]
    D --> H["数据与知识基础设施"]
    E --> H
    F --> H
    G --> H
    B --> I["Observability"]
    C --> I
    D --> I
    E --> I
    I --> J["Evaluation System"]
    J --> K["实验对比与错误归因"]
    K -.策略优化.-> B
    K -.知识优化.-> C
```

三个过程：

- **构建**：从原始环境中建立知识、语义和工具。
- **运行**：Agent 利用这些能力完成任务。
- **评估**：验证执行效果，发现问题并优化策略。

## 5. 各引擎开发范围

### 5.1 Agent Runtime（技术核心）

自研轻量 Runtime，LangGraph 作为对照实现。

| 功能 | 研究内容 |
| --- | --- |
| Agent Loop | 模型决策、执行循环、终止机制 |
| Planning | 任务拆分、动态重规划 |
| Function Calling | 结构化工具调用 |
| Tool Registry | 工具注册与动态发现 |
| MCP | 标准化工具接入 |
| Skills | 技能按需加载 |
| State Machine | 状态生命周期 |
| Checkpoint | 状态持久化与恢复 |
| Human-in-the-Loop | 人工干预 |
| Error Recovery | 重试、降级、异常恢复 |
| Multi-Agent | 子任务分配、协作 |
| Execution Guard | 权限、预算、幂等控制 |
| Sandbox | 隔离执行环境（后期） |

**面试重点：能脱离框架解释 Agent 如何运行、如何保证执行可靠性。**

### 5.2 Context Engineering

Agent 能力很大程度上取决于每次模型调用时获得了哪些信息。

```mermaid
flowchart TB
    A["用户任务"] --> B["上下文规划器"]
    B --> C["业务语义"]
    B --> D["知识证据"]
    B --> E["历史记忆"]
    B --> F["可用工具"]
    C --> G["相关性排序"]
    D --> G
    E --> G
    F --> G
    G --> H["冲突检测与去重"]
    H --> I["Token 预算分配"]
    I --> J["上下文压缩"]
    J --> K["模型调用"]
```

核心功能：Dynamic Context、Token Budget、Context Compression、Tool Retrieval、Memory Retrieval、Context Isolation、Context Cache、Evidence Ranking、Context Inspector。

目标：能直接查看每次模型调用的上下文组成，解释为什么加入了某段知识、为什么丢弃了另一段。

### 5.3 RAG Engine

| 方向 | 内容 |
| --- | --- |
| Document Parsing | PDF、Word、Markdown、Excel |
| Chunking | 固定、语义、父子分块 |
| Embedding | 多语言向量化 |
| Vector / Sparse / Hybrid | HNSW、BM25、RRF 融合 |
| Reranker | 相关性重排 |
| Query Rewrite / Multi-Query | 查询改写与扩展 |
| GraphRAG | 多跳关系检索 |
| Agentic RAG | Agent 自主决定检索策略 |
| Citation | 引用与证据溯源 |

自实现核心算法（RRF、上下文构建、检索策略路由），底层检索组件可替换。

### 5.4 Ontology Engine

**自动解析**：数据库 Schema、数据值语义、枚举与状态码、业务术语 / 关系 / 规则 / 约束 / 逻辑、API 能力。

**语义建模**：概念、属性、关系、语义、约束、规则、实例、证据、能力映射。（阶段 2 后端已实现，见 [modules/02-ontology.md](modules/02-ontology.md)）

**Agent 语义增强**（区别于传统本体平台的关键）：Agent 面对几百个 API 时，根据本体关系发现——当前任务涉及哪些业务对象、哪些工具能获取这些对象、工具需要哪些前置条件、哪些工具输出可作为下一步输入、哪些操作违反业务约束。由此辅助工具选择和执行规划。

### 5.5 Observability

回答：**Agent 运行过程中究竟发生了什么？**

Trace、Span、Model Calls、Tool Calls、Retrieval、Context Snapshot、State Snapshot、Token Usage、Cost、Latency、Exception、Replay。

产品形态：类似浏览器 DevTools 的 Agent 调试器。

### 5.6 Evaluation System（独立）

| 对比 | Observability | Evaluation |
| --- | --- | --- |
| 目标 | 知道发生了什么 | 判断执行得怎么样 |
| 数据来源 | 实际执行记录 | 测试集、标准答案、运行记录 |
| 核心能力 | 追踪、监控、回放 | 评分、对比、实验 |
| 关注 | 为什么失败 | 如何证明优化有效 |
| 产出 | 执行轨迹 | 评估报告 |

```mermaid
flowchart TB
    A["评测数据集"] --> B["实验管理"]
    C["被评估对象"] --> B
    D["评估器配置"] --> B
    B --> E["批量执行引擎"]
    E --> F["确定性评分"]
    E --> G["模型辅助评分"]
    E --> H["人工评分"]
    F --> I["结果聚合"]
    G --> I
    H --> I
    I --> J["指标分析"]
    I --> K["错误归因"]
    I --> L["版本对比"]
    J --> M["回归测试与发布检查"]
    K --> M
    L --> M
```

六个评估维度：LLM（结构化输出成功率、指令遵循、延迟、成本）、RAG（Recall@K、MRR、NDCG）、Ontology（概念准确率、关系 F1、约束通过率）、Context（证据覆盖率、冗余率、Token 利用率）、Agent（任务成功率、工具选择准确率、参数正确率）、System（P95 延迟、资源消耗、异常恢复率）。

评估器接口统一，支持：Exact Match、Rule-based、Semantic Similarity、LLM-as-a-Judge、Trajectory、Human、Custom。模型裁判必须结合人工复核校准。

实验设计示例：

| 实验 | 配置 |
| --- | --- |
| EXP-001 | 原始 LLM |
| EXP-002 | LLM + RAG |
| EXP-003 | LLM + Hybrid RAG |
| EXP-004 | LLM + RAG + Ontology |
| EXP-005 | LLM + 动态上下文 |
| EXP-006 | 完整 Agent Runtime |

要能回答：本体到底有没有用？Reranker 值不值得？Multi-Agent 是否优于 Single Agent？更强模型能否替代知识工程？上下文压缩是否降低成功率？

## 6. 产品菜单

| 一级 | 二级 |
| --- | --- |
| 01 Workspace | 项目概览、环境管理、资源配置 |
| 02 Explorer | 数据源、文档、API、Schema 探索 |
| 03 Ontology | AI 解析、语义模型、知识关系、约束 |
| 04 Retrieval | 知识索引、检索策略、检索实验 |
| 05 Context | 上下文构建、预算、记忆、压缩 |
| 06 Agents | Runtime、Agent、Tools、MCP、Skills |
| 07 Playground | Agent 调试、任务执行、状态查看 |
| 08 Observability | Traces、Spans、快照、成本、回放 |
| 09 Evaluation | 数据集、评估器、实验、结果、回归测试 |
| 10 Settings | 模型、连接、系统参数 |

重点打磨三个工作台：**Knowledge Explorer**（AI 如何理解陌生环境）、**Agent Debugger**（AI 如何构建上下文并执行）、**Evaluation Lab**（如何验证能力与优化效果）。

## 7. 技术选型

| 领域 | 方案 |
| --- | --- |
| 前端 | React 19 + TypeScript + Vite + Ant Design + React Flow + ECharts |
| 工程管理 | pnpm + uv |
| 后端 | Python 3.11+ / FastAPI |
| 数据 | SQLAlchemy + Alembic + Pydantic v2 |
| 数据库 | PostgreSQL + pgvector（本地 SQLite 覆盖阶段 1～2） |
| 图谱 | PostgreSQL 起步，按需 Neo4j |
| 缓存 / 任务 | Redis |
| 模型 | Qwen / DeepSeek，经 LLM Gateway 可替换 |
| Agent | **自研轻量 Runtime + LangGraph 对照** |
| 工具协议 | MCP |
| 评估 | **自研评估核心 + Ragas / DeepEval 对照** |
| 可观测 | OpenTelemetry + 自研 Trace Viewer |
| 部署 / CI | Docker Compose + GitHub Actions |

## 8. 路线图

| 版本 | 周期 | 核心交付 | 状态 |
| --- | --- | --- | --- |
| V0.1 | — | 纯标准库实验原型（ChatGPT 侧完成，不进入本仓库） | 已完成 |
| V0.2 | 第 1～2 周 | 正式工程 Agent Runtime：Loop / Tool Registry / State / Checkpoint / Guard | **进行中** |
| V0.3 | 第 3～4 周 | RAG、文档解析、混合检索、RRF | 计划 |
| V0.4 | 第 5～6 周 | 本体自动解析、语义建模、Agent 语义增强 | 部分完成（阶段 2 后端） |
| V0.5 | 第 7～8 周 | Context Engine、MCP、Skills、Memory | 计划 |
| V0.6 | 第 9 周 | Agent Debugger、Trace、Checkpoint 恢复 | 计划 |
| V0.7 | 第 10～11 周 | 独立评估系统、实验管理、错误归因 | 计划 |
| V1.0 | 第 12 周 | 集成验证、部署、技术文档、作品集 | 计划 |

**注意**：本文的 V0.x 版本号与 [03-roadmap.md](03-roadmap.md) 的「阶段 1～6」是两套体系。以本文为准；03 的阶段 1～2 已完成的工作对应本文 V0.2 之前的基础设施。

## 9. 最终三个技术成果

1. **一套自研 Agent Runtime**——底层工程能力。
2. **一套基于本体和 RAG 的动态上下文引擎**——知识工程与技术创新。
3. **一套独立的 Agent 评估与可观测系统**——系统设计与实验验证。

三者组合：有广度、有深度、符合从前端 / 企业应用开发向高级 AI 应用工程师转型的目标。

## 10. 原则

- **冻结六个方向**，不加新大型模块。
- **自研为主，框架为对照**：Runtime、评估核心、Trace Viewer 自己写；LangGraph、Ragas 用来对比和验证。
- **每个引擎都要能用实验证明价值**：没有对照实验的功能不算完成。
- **业务领域可替换**：投资企业风险管理是第一个领域，但任何领域逻辑不进平台层。
- **展示 Agentic AI，不宣称 AGI**。
