# CogniGraph

> 面向复杂业务的智能知识建模与 Agent 执行平台

CogniGraph 不是一个「本体建模系统 + RAG 知识库」的拼盘，它要回答一个有技术含量的问题：

> 如何让大模型不仅能够检索知识，还能够理解业务概念、识别实体关系、遵循业务约束、进行多步推理，并最终调用工具完成任务？

业务背景取自国企投资管理、本体平台、财务风险传导、业务指标体系等真实场景。

## 定位

- **目标**：一个有产品完整度的个人旗舰项目，用于证明 AI 应用架构设计、Agent 工程、知识工程、复杂系统开发四方面能力。
- **差异化**：**本体驱动的知识理解和可验证推理**。
- **定位边界**：展示的是 Agentic AI（规划、记忆、工具使用、持续任务执行），不宣称 AGI。
- **原则**：不把所有热门技术学一遍；不重新造轮子，重点是理解原理、合理设计架构、能解释选型理由。

## 三条技术主线

| 主线 | 体现的能力 |
| --- | --- |
| 本体 | 知识表示、语义建模、业务抽象、复杂数据建模 |
| RAG | 检索算法、知识增强、上下文工程、答案可靠性 |
| Agent | 状态管理、任务规划、工具调用、执行控制、智能体工程化 |

闭环：

```
原始数据与业务文档（结构化数据 · PDF · Word · Excel）
        ↓
Ontology + Knowledge Graph（概念 · 语义 · 关系 · 规则 · 约束）
        ↓
Hybrid RAG + GraphRAG（检索 · 重排 · 推理 · 证据）
        ↓
Agent Runtime（Planning · MCP · Skills · Memory · Multi-Agent）
        ↓
可验证的智能任务执行（报告 · 分析 · 决策辅助 · 工具执行 · 审计）
        ↓
评测反馈与知识持续优化
```

## 六个子系统

| 子系统 | 职责 |
| --- | --- |
| 知识资产中心 Knowledge Hub | 文档解析、切分、向量化、版本管理、增量同步 |
| AI 本体建模中心 Ontology Studio | AI 辅助抽取概念/关系/规则，校验、审核、发布、版本管理 |
| 智能知识检索中心 RAG Engine | Vector / BM25 / Hybrid / GraphRAG，改写、重排、引用溯源 |
| Agent 智能体中心 Agent Studio | 有状态 Agent Runtime：规划、工具、MCP、记忆、多 Agent、人工审批、回放 |
| 推理与决策中心 Reasoning Engine | 规则匹配、约束推理、风险传导分析、推理路径 |
| AI 评测与可观测中心 Evaluation Center | Ragas 指标、Agent 任务评测、Langfuse 全链路追踪 |

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/01-vision.md](docs/01-vision.md) | 项目定位、目标、技术主线、面试叙述 |
| [docs/02-architecture.md](docs/02-architecture.md) | 五层技术架构、六个子系统、技术选型 |
| [docs/03-roadmap.md](docs/03-roadmap.md) | 12～14 周实施计划与阶段交付 |
| [docs/04-demos.md](docs/04-demos.md) | 三个核心 Demo 的脚本与展示点 |
| [docs/05-tech-radar.md](docs/05-tech-radar.md) | 技术热点评估与参考项目 |
| [docs/06-decisions.md](docs/06-decisions.md) | 待确认事项、默认假设、架构决策记录 |
| [docs/07-development.md](docs/07-development.md) | 分支模型、提交规范、协作流程 |

## 开发模式

文档先行，代码在 `develop` 及 `feature/*` 分支开发，稳定后合并到 `main`。详见 [docs/07-development.md](docs/07-development.md)。

## 状态

- [x] 项目立项与文档（2026-12-23）
- [ ] 阶段 1：架构与 AI 基础设施
- [ ] 阶段 2：Ontology Studio
- [ ] 阶段 3：RAG Engine
- [ ] 阶段 4：Agent Studio
- [ ] 阶段 5：Reasoning & Evaluation
- [ ] 阶段 6：打磨与面试准备
