# CogniGraph

> 本体驱动的企业智能体能力平台 · Ontology-driven Agentic Enterprise Intelligence

CogniGraph 要回答的问题：

> **AI 在企业环境中，无法稳定地获得、使用和执行企业知识。**

目标是让 AI 从一个通用知识理解者，变成一个**受企业知识、规则、数据和权限约束的可靠执行者**：

- **Understand** 理解业务：本体统一业务语义、数据口径、实体关系、规则和约束
- **Reason** 基于证据推理：正确的数据、适用的规则、可追溯的证据
- **Execute** 完成业务任务：规划、调用工具、分析、生成成果，并接受验证与审计

核心创新是**可执行业务知识（Executable Knowledge）**：把企业专家的知识、判断标准和工作方法，沉淀为可被不同 Agent 复用的业务能力。第一个业务领域是投资企业经营分析与风险管理。详见 [docs/08-positioning.md](docs/08-positioning.md)。

业务背景取自国企投资管理、本体平台、财务风险传导、业务指标体系等真实场景。

## 定位

- **目标**：一个有产品完整度的个人旗舰项目，用于证明 AI 应用架构设计、Agent 工程、知识工程、复杂系统开发四方面能力。
- **差异化**：**可执行业务知识**——本体驱动的语义、规则与能力资产，以及受治理的 Agent 执行。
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

## 代码结构

```
backend/    FastAPI · app/llm（Gateway、路由、模型注册表）· app/documents（解析、切分、分类打标）· app/ontology（元模型、校验器、规则引擎）· Alembic 迁移 · 测试
frontend/   React 19 + TypeScript + Ant Design · 总览 / 知识资产中心 / LLM Gateway（Ontology Studio 页面待开发）
deploy/     Docker Compose、Nginx、Dockerfile
docs/       定位、PRD、架构、路线图、决策记录、模块设计
```

## 文档

| 文档 | 内容 |
| --- | --- |
| [docs/08-positioning.md](docs/08-positioning.md) | **当前有效定位**：从知识库到企业能力引擎（与早期文档冲突时以此为准） |
| [docs/09-prd.md](docs/09-prd.md) | 产品需求规格说明书草案：架构、功能拆分、数据库、14 周计划、验收标准 |
| [docs/01-vision.md](docs/01-vision.md) | 早期定位、目标、技术主线、面试叙述 |
| [docs/02-architecture.md](docs/02-architecture.md) | 五层技术架构、六个子系统、技术选型 |
| [docs/03-roadmap.md](docs/03-roadmap.md) | 12～14 周实施计划与阶段交付 |
| [docs/04-demos.md](docs/04-demos.md) | 三个核心 Demo 的脚本与展示点 |
| [docs/05-tech-radar.md](docs/05-tech-radar.md) | 技术热点评估与参考项目 |
| [docs/06-decisions.md](docs/06-decisions.md) | 待确认事项、默认假设、架构决策记录 |
| [docs/07-development.md](docs/07-development.md) | 分支模型、提交规范、协作流程 |
| [docs/modules/01-database.md](docs/modules/01-database.md) | 数据库：阶段 1～2 已落地表、存储分工、后续规划 |
| [docs/modules/02-ontology.md](docs/modules/02-ontology.md) | Ontology Studio：元模型、校验器、规则引擎、Capability DSL、API |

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

- [x] 项目立项与文档（2026-12-23）
- [x] 阶段 1：架构与 AI 基础设施——后端骨架、LLM Gateway、文档入库、前端骨架（待合并 main）
- [x] 阶段 2 后端：本体元模型、版本状态机、结构/实例校验、规则引擎、Capability 结构校验、证据审核（2026-12-24，待合并 main）
- [ ] 阶段 2 前端：Ontology Studio 页面（概念树、关系编辑器、规则/能力编辑、审核）
- [ ] 阶段 2 AI 抽取：文档 → 候选概念/关系/规则 + Evidence（W4）
- [ ] 阶段 3：RAG Engine
- [ ] 阶段 4：Agent Studio
- [ ] 阶段 5：Reasoning & Evaluation
- [ ] 阶段 6：打磨与面试准备
