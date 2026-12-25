# 06 · 待确认事项与架构决策记录

> 2026-12-24：平台定位调整为「知识增强型智能体工程与评估平台」，见 [10-platform-vision.md](10-platform-vision.md)。下表「定位（修订）」及之前的定位条目为历史记录。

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
| 平台定位（第三次） | Knowledge-Enhanced Agent Engineering Platform：六大引擎，Agent Runtime 为核心（25%），评估系统独立；六方向冻结 | 2026-12-24 |
| Agent 实现 | 自研轻量 Runtime 为主，LangGraph 作为对照实现 | 2026-12-24 |
| 评估实现 | 自研评估核心，Ragas / DeepEval 作为对照；评估系统可独立运行 | 2026-12-24 |
| 可观测实现 | OpenTelemetry + 自研 Trace Viewer，不直接依赖 Langfuse | 2026-12-24 |
| 图谱存储 | PostgreSQL 起步，按需引入 Neo4j | 2026-12-24 |
| V0.1 原型 | ChatGPT 侧纯标准库原型不进入本仓库，正式工程从头实现 | 2026-12-24 |

### 关于 Q1～Q3

Q1（目标岗位）已由用户明确为高级 AI 应用 / Agent 工程师。Q2（面试层次）相应调整为高级，突出底层原理、系统设计和技术创新。Q3（开发策略）仍按全栈独立完成推进。

## 三、架构决策记录（ADR）

> ADR-001～004 为阶段 1 决策；ADR-005～006 为 Ontology 后端决策，在 10 定位下继续有效（Ontology Engine 的核心资产）。与 10 冲突的后续决策以 10 为准。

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

### ADR-007 · Agent Runtime 的事件是唯一副作用

- **状态**：已采纳（V0.2）
- **背景**：Observability、Evaluation、前端 SSE 都需要知道 Runtime 内部发生了什么；如果各自埋点，Runtime 会被观测代码污染
- **决定**：Runtime 不直接写 Trace 表、不推 SSE，只调 `EventSink.on_event(Event)`。`Event` 带 `run_id / seq / iteration / parent`，构成树；`InMemorySink`（测试）、`DBEventSink`（落 `agent_events`）、`CompositeSink`（扇出，单 sink 异常不影响主流程）
- **影响**：加新观测能力 = 加一个 sink，不改 Runtime。Evaluation System 从 `agent_events` 取轨迹，与 Runtime 零耦合

### ADR-008 · HITL 审批采用"暂停 + Checkpoint + 返回"，不阻塞等待

- **状态**：已采纳（V0.2）
- **背景**：工具标 `requires_approval=True` 时需要人工确认；HTTP 请求不该挂几分钟等人，进程重启也不能丢状态
- **决定**：遇到需审批的工具 → 状态置 `waiting_human` → 发 `approval_requested` → 存 Checkpoint → **返回**。`resume(run_id, approved)` 从 Checkpoint 加载后继续循环
- **影响**：任意实例都能 resume（多实例部署友好）；`pending_approval` 必须在 state 里可序列化；审批结果作为 tool message 喂回模型

### ADR-009 · 工具错误是结果，Guard 硬拦截才终止

- **状态**：已采纳（V0.2）
- **背景**：Agent 调工具失败是常态（参数错、服务挂）；一失败就终止会让 Agent 很脆弱
- **决定**：handler 抛异常 → `{"error": "..."}` 作为 tool message 返回模型，让它重试或换路。只有 Guard 的 `fatal=True`（迭代上限、预算耗尽）才结束 run。模型未配置（`NoModelAvailable`）是基础设施错误，直接向上抛，不记为任务失败
- **影响**：`usage.tool_errors` 单独计数供 Evaluation 分析；软拦截（allowlist）也走同一路径

### ADR-010 · RAG 索引用可序列化内存结构，起步不用 FTS5 / pgvector

- **状态**：已采纳（V0.3）
- **背景**：SQLite 有 FTS5 但 PG 没有；pgvector 要 Docker。对照实验要求同一 Retriever 在两种 DB 上行为一致
- **决定**：BM25 与向量都自写为纯 Python，索引序列化到 `rag_indexes` 表的 JSON 列。几千 chunk 够快；万级以上再换 pgvector / HNSW，只替换 `BM25Index` / `VectorIndex` 实现
- **影响**：多一个 JSON 列的存储开销；换来零外部依赖、可测试、面试能逐行讲清公式

### ADR-011 · HashingEmbedder 作为无密钥 baseline，不带符号

- **状态**：已采纳（V0.3）
- **背景**：本地 / CI 没有 embedding 服务密钥，但链路必须能完整跑通并有对照基线
- **决定**：`HashingEmbedder`（CJK bigram → sha1 → 桶，全 +1，L2 归一化）。有 `DASHSCOPE_API_KEY` 时 `default_embedder()` 自动切 `APIEmbedder`，索引按 embedder 名缓存，不匹配自动重建
- **理由**：带符号 hashing 在短 query vs 长 doc 时噪声压过信号，余弦可为负（实测 -0.04）；全 +1 实测相关 0.34 / 无关 0.10
- **影响**：它是 baseline 不是生产方案；Evaluation 的 EXP-002（关键词）vs EXP-003（混合）就用它

### ADR-012 · 评估核心零依赖：Target 协议隔离一切外部模块

- **状态**：已采纳（V0.7）
- **背景**：评估系统要能独立运行、能接其他 Agent 项目；如果它 import Runtime / RAG 的类型，就被本项目锁死
- **决定**：`evaluation/` 包除 `targets.py`（适配器）外不 import 其他 app 模块。协议三行：`run(input) -> (output, trace, latency_ms, error)`。评估器注册表可扩展，新增 LLM-judge 不改 Runner
- **影响**：trace 是松散 JSON，字段约定（events / iterations / bm25_candidates）写在各 Target 适配器里；跨项目评测时第三方只需实现 Target 协议