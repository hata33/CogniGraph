# 06 · 待确认事项与架构决策记录

## 一、待确认事项

以下三项会影响架构深度、工作量和选型。**尚未最终确定**，当前按「默认假设」推进，确认后更新本文件。

### Q1. 目标岗位

选项：

- AI 应用开发工程师 / Agent 工程师
- AI 平台研发工程师
- 大模型应用架构师
- AI 全栈工程师
- 高级前端 / AI 产品研发工程师

**默认假设**：以 AI 应用开发 / Agent 工程为主方向，兼顾 AI 平台研发。

### Q2. 面试技术层次

选项：

- 初中级：重点体现技术实践能力
- 中高级：突出架构设计和独立开发能力
- 高级：突出底层原理、系统设计和技术创新

**默认假设**：中高级，突出架构设计和独立开发能力。

### Q3. 项目开发策略

选项：

- 全栈独立完成，尽可能展示技术广度和深度
- 重点深耕 Python、RAG、Agent 后端
- 重点深耕 React、AI 前端与可视化

**默认假设**：全栈独立完成。

## 二、已定事项

| 事项 | 决定 | 日期 |
| --- | --- | --- |
| 项目名称 | CogniGraph | 2026-12-23 |
| 定位 | 本体驱动的知识建模与 Agent 执行平台 | 2026-12-23 |
| 差异化 | 本体驱动的知识理解和可验证推理 | 2026-12-23 |
| 开发模式 | 文档先行；`develop` / `feature/*` 开发，稳定后合并 `main` | 2026-12-23 |
| 阶段计划 | 12～14 周，六个阶段 | 2026-12-23 |
| 定位（修订） | 让 AI 成为受企业知识、规则、数据和权限约束的可靠执行者；方向为 Ontology-driven Agentic Enterprise Intelligence | 2026-12-23 |
| 核心创新 | 可执行业务知识（Executable Knowledge）：规则、流程、Capability 成为可执行资产 | 2026-12-23 |
| 第一个业务领域 | 投资企业经营分析与风险管理，以领域插件形式实现，不写死在底层 | 2026-12-23 |
| 目标岗位 | 高级 AI 应用 / Agent 工程师 | 2026-12-23 |

### 关于 Q1～Q3

Q1（目标岗位）已由用户明确为高级 AI 应用 / Agent 工程师。Q2（面试层次）相应调整为高级，突出底层原理、系统设计和技术创新。Q3（开发策略）仍按全栈独立完成推进。

## 三、架构决策记录（ADR）

### ADR-001 · 第一版采用模块化单体，不做微服务

- **状态**：已采纳
- **背景**：一个人开发，需要同时表现架构设计能力并控制服务治理成本
- **决定**：模块化单体 + 独立 AI Worker；模型调用统一走 LLM Gateway；后期按负载再拆
- **影响**：模块间通过清晰的领域边界和 API 协作，不允许跨模块直接访问对方的数据表

### ADR-002 · LLM Gateway 自行实现，不引入 LiteLLM

- **状态**：已采纳（阶段 1）
- **背景**：PRD 技术选型列的是 LiteLLM。需要的只是按任务路由、降级、超时、用量统计
- **选项**：LiteLLM 代理 / LangChain 模型抽象 / 基于 httpx 直接调用 OpenAI 兼容接口
- **决定**：自行实现（`backend/app/llm/`），模型注册在 `config/models.yaml`
- **理由**：供应商都是 OpenAI 兼容接口；路由与降级是项目的展示点，自己写才能在面试中逐层讲清，且少一层依赖
- **影响**：若后续要接入非兼容协议的模型或需要 LiteLLM 的成本看板，再在其前面加适配层

### ADR-003 · 本地开发使用 SQLite，部署使用 PostgreSQL

- **状态**：已采纳（阶段 1）
- **背景**：开发机没有 Docker，无法本地运行 PostgreSQL / Neo4j
- **决定**：`CG_DATABASE_URL` 切换；默认 SQLite，Compose 环境用 PostgreSQL + pgvector
- **影响**：在用 pgvector / tsvector / Schema 之前，SQLite 只覆盖阶段 1～2 的功能；阶段 3（RAG）起必须以 PostgreSQL 为准

### ADR-004 · 文档入库在阶段 1 同步执行

- **状态**：已采纳，**引入 Worker 时须重新评估**
- **决定**：上传请求内同步完成解析、切分、分类打标
- **理由**：阶段 1 没有 Celery / Redis；同步流程便于测试
- **影响**：大文件或慢模型会阻塞请求；引入 Worker 后改为异步 Pipeline

### ADR-005 · 本体元模型：事实 / 关系 / 规则三类知识分表，Capability 作为一等对象

- **状态**：已采纳（阶段 2）
- **背景**：定位修订（08-positioning）后，本体不再只是"给 LLM 补词汇"，而要成为 Agent 可用、可校验、可执行的语义契约。传统本体（RDFS/OWL）只有 Class / Property / Individual，表达不了"业务传导假设"和"可执行能力"
- **选项**：直接用 OWL + rdflib + pySHACL；只做实体关系图谱；自建关系型元模型
- **决定**：自建元模型（`app/ontology/models.py`）。`InstanceRelation.kind` 区分 observed / hypothesis / derived；`Relation.kind=causal_hypothesis` 必须带 confidence；`Capability` 表用步骤 DSL 编排 `builtin.* / tool.* / capability.* / llm.*`
- **理由**：三类知识的可信度与验证方式不同（事实看数据源，关系看文档证据，规则看版本与适用范围），混在一起无法回答"这个结论依据是什么"。OWL 链路对个人项目太重，且面试价值在于讲清 SHACL 的 NodeShape 思路而非堆依赖
- **影响**：不引入 pySHACL / rdflib；校验器自写（`validator.py`），只覆盖 required / datatype / range / cardinality / integrity 五类。Capability 在阶段 2 只做结构校验，执行器在阶段 4 作为 Skill 实现。Neo4j 仍只是关系投影，事实与规则留在 PostgreSQL

### ADR-006 · 规则引擎为纯函数，数据缺失不触发

- **状态**：已采纳（阶段 2）
- **背景**：风险判断必须可复现、可审计；LLM 推理"资产负债率是否超标"不可靠也不可解释
- **决定**：`rules.py` 零依赖（只引 `constants.py`），条件树 `{attr, op, value}` / `{all|any|not}` 递归评估。事实缺失时条件为 `False`，并通过 `missing_attrs()` 显式报告
- **理由**：规则命中要能回答"当时按哪版规则、哪些数据判的"。数据缺失 ≠ 未触发，必须让下游能区分
- **影响**：规则绑定 `version_id`，published 版本只读；`then` 是声明式结果（level / action / message），真正执行（创建预警等）由 Agent 层决定
