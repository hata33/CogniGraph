# CogniGraph

> Knowledge-Enhanced Agent Engineering Platform · 知识增强型智能体工程与评估平台

CogniGraph 要回答的问题：

> **当一个 Agent 进入陌生的业务环境时，如何让它以更低的成本理解环境、获取知识、选择工具、完成任务，并持续验证和优化执行效果？**

三个过程：**构建**（从原始环境建立知识、语义、工具）→ **运行**（Agent 利用这些能力完成任务）→ **评估**（验证效果、发现问题、优化策略）。

业务场景可以替换，底层技术能力可以复用。详见 [docs/10-platform-vision.md](docs/10-platform-vision.md)。

## 六大核心技术引擎

| 引擎 | 投入 | 回答的问题 |
| --- | ---: | --- |
| Agent Runtime | 25% | Agent 如何运行、如何保证执行可靠 |
| Context Engineering | 20% | 每次模型调用时，模型究竟看到了什么 |
| RAG Engine | 15% | 如何从环境中获取正确的证据 |
| Ontology Engine | 15% | 如何统一业务语义、辅助工具选择 |
| Observability | 10% | 运行过程中发生了什么 |
| Evaluation System | 15% | 如何证明优化有效 |

六个方向已冻结，不再增加新的大型模块。

## 定位

- **目标**：2027 年春季高级 AI 应用开发工程师 / Agent 工程师求职旗舰项目。
- **三个最终成果**：自研 Agent Runtime；基于本体和 RAG 的动态上下文引擎；独立的 Agent 评估与可观测系统。
- **原则**：自研为主、框架为对照（LangGraph / Ragas 用于对比）；每个引擎都要能用对照实验证明价值；展示 Agentic AI，不宣称 AGI。

## 代码结构

```
backend/    FastAPI · app/llm（Gateway）· app/documents（解析、切分）· app/ontology（元模型、校验器、规则引擎）· app/agent（Runtime，V0.2 开发中）· Alembic · 测试
frontend/   React 19 + TS + AntD · 总览 / 知识资产 / LLM Gateway / Agent Debugger / Ontology Studio / Evaluation Lab / RAG Playground
deploy/     Docker Compose、Nginx、Dockerfile
docs/       10-platform-vision 为最高定位；模块设计在 docs/modules/
```

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/10-platform-vision.md](docs/10-platform-vision.md) | **最高优先级定位**：六大引擎、架构、路线图 V0.1～V1.0（与其他文档冲突以此为准） |
| [docs/08-positioning.md](docs/08-positioning.md) | 历史定位：从知识库到企业能力引擎（已被 10 取代，技术内容仍有效） |
| [docs/09-prd.md](docs/09-prd.md) | PRD 草案 V0.1：功能拆分、数据库、验收标准（菜单结构待按 10 重写） |
| [docs/01-vision.md](docs/01-vision.md) | 早期定位、目标、技术主线、面试叙述 |
| [docs/02-architecture.md](docs/02-architecture.md) | 五层技术架构、六个子系统、技术选型 |
| [docs/03-roadmap.md](docs/03-roadmap.md) | 早期 12～14 周计划（阶段体系已被 10 的 V0.x 取代，阶段 1～2 的成果保留） |
| [docs/04-demos.md](docs/04-demos.md) | 三个核心 Demo 的脚本与展示点 |
| [docs/05-tech-radar.md](docs/05-tech-radar.md) | 技术热点评估与参考项目 |
| [docs/06-decisions.md](docs/06-decisions.md) | 待确认事项、默认假设、架构决策记录 |
| [docs/07-development.md](docs/07-development.md) | 分支模型、提交规范、协作流程 |
| [docs/modules/01-database.md](docs/modules/01-database.md) | 数据库：阶段 1～2 已落地表、存储分工、后续规划 |
| [docs/modules/02-ontology.md](docs/modules/02-ontology.md) | Ontology Studio：元模型、校验器、规则引擎、Capability DSL、API |
| [docs/modules/03-agent-runtime.md](docs/modules/03-agent-runtime.md) | Agent Runtime：Loop、State、Tool Registry、Checkpoint、Guard、事件模型、Context Engine（V0.2） |
| [docs/modules/04-rag.md](docs/modules/04-rag.md) | RAG Engine：分词、BM25、向量、RRF、Retriever、索引器（V0.3） |
| [docs/modules/05-evaluation.md](docs/modules/05-evaluation.md) | Evaluation System：评估器、Target 协议、归因、对比（V0.7 骨架） |
| [docs/modules/06-lightrag-integration.md](docs/modules/06-lightrag-integration.md) | LightRAG 集成：桥接层四坑、图谱索引生命周期、Agent 工具（V0.8） |
| [docs/modules/07-deepeval-integration.md](docs/modules/07-deepeval-integration.md) | DeepEval 官方对照：Provider 协议、四态语义、指标映射表（V0.8） |
| [docs/modules/08-unified-retrieval.md](docs/modules/08-unified-retrieval.md) | 统一检索协议：字段诚实原则、可比范围声明（V0.8） |
| [docs/modules/09-evaluation-benchmark.md](docs/modules/09-evaluation-benchmark.md) | 评估基准：数据集设计、实验 A/B/C（V0.8） |
| [docs/experiments/](docs/experiments/) | 对照实验报告（真实结果 JSON 在 results/） |
| [docs/interview/](docs/interview/) | 面试准备：52 题集、介绍三层版、演示指南、源码阅读与两周计划 |

## 开发模式

文档先行，代码在 `develop` 及 `feature/*` 分支开发，稳定后合并到 `main`。详见 [docs/07-development.md](docs/07-development.md)。

## 本地开发

前置：Python 3.11+、[uv](https://docs.astral.sh/uv/)、Node 20+、pnpm。没有 Docker 也能跑，数据库默认 SQLite。

```bash
cp .env.example backend/.env      # 填入 DEEPSEEK_API_KEY / DASHSCOPE_API_KEY（可不填）
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000

# 另一个终端
cd frontend && pnpm install && pnpm dev   # http://localhost:5173
```

没有模型密钥时：文档可解析、切分；分类打标与模型调用不可用（接口返回 503）。

有 Docker 时：`docker compose -f deploy/compose.yaml up --build`，访问 http://localhost:8080。

## 验证

```bash
cd backend && uv run pytest && uv run ruff check app tests
cd frontend && pnpm build && pnpm lint
```

## 状态

- [x] 基础设施：后端骨架、LLM Gateway、文档入库、前端骨架（2026-12-23）
- [x] Ontology Engine 后端：元模型、版本状态机、校验器、规则引擎、Capability、证据审核（2026-12-24）
- [x] **V0.2 Agent Runtime**：自研 Loop、Tool Registry（schema 自动生成）、State、Guard（4 种）、Checkpoint、HITL 暂停/恢复、事件模型、内置本体工具（2026-12-24，待合并 main）
- [x] **Context Engine 骨架**：token 估算、预算分配、工具筛选（all/allowlist/tags）、三级历史压缩、`context_assembled` 事件、Inspector 回放端点（2026-12-24）
- [x] **Agent Debugger 前端**：Runs 列表 / 事件时间线（按迭代分组）/ Context Inspector / Checkpoint 回放 / HITL 审批恢复（2026-12-25）
- [x] **Evaluation System 骨架**：8 种评估器（含 ranking、llm_judge、ndcg）、3 种 Target、错误归因、实验对比、并行执行、Human 人工复核接口（2026-12-25）
- [x] **V0.8 可靠性修复**：RuntimeFactory 统一四处构建（/run 与 /stream 契约一致、resume 全配置还原、并发恢复抢占）、HITL 多工具批次持久化与游标续跑、RAG 重复检索调用消除、Windows 兼容（tiktoken 词表/MCP env）（2026-12-27）
- [x] **V0.8 LightRAG 深度集成**：统一检索协议（Native/LightRAG 同一 Provider 接口）、图谱索引生命周期（状态机/代数/失败重试）、知识库双索引管线、Agent search_graph 工具（Token 预算截断）（2026-12-27）
- [x] **V0.8 DeepEval 官方对照**：可选依赖组、Provider 协议四态语义、GatewayJudgeModel、7 个官方指标真实调用、native↔deepeval 映射表（2026-12-27）
- [x] **V0.8 评估基准**：虚构企业风险数据集（12 文档 + 60 题，答案机器可溯）、实验 A/B/C 真实结果落盘、评估框架前端切换（2026-12-27）
- [x] **Evaluation Lab 页面**：数据集管理、实验运行（RAG 模式对照）、结果详情（归因 + 人工复核按钮）、多实验对比（2026-12-25）
- [x] **Ontology Studio 页面**：版本治理（校验/发布/Diff）、概念树、关系、规则、能力、证据审核（2026-12-25）
- [x] **Agent Memory**：长期记忆表 + BM25 检索 + remember/recall_memory 工具 + Runtime 自动召回注入（2026-12-25）
- [x] **分块策略**：语义切分（嵌入相似度断开）与父子分块（child 命中、parent 拼上下文）（2026-12-25）
- [x] **V0.3 RAG Engine 骨架**：CJK bigram、Okapi BM25（纯 Python）、Hashing / API Embedder、RRF、三模式对照 API、索引持久化、`search_knowledge` Agent 工具（2026-12-24）
- [ ] V0.3 剩余：语义 chunking、LLM Query Rewrite、BGE Reranker、真 embedding 实测
- [ ] V0.4 Ontology Engine：自动解析、Agent 语义增强（后端已有）
- [ ] V0.5 Context Engine、MCP、Skills、Memory
- [ ] V0.6 Agent Debugger、Trace、Checkpoint 恢复
- [x] V0.7 独立评估系统、实验管理、错误归因（骨架，LLM-judge / 人工评分待做）
- [ ] V1.0 集成验证、部署、作品集