# 09 · 产品需求规格说明书（草案 V0.2）

> 平台定位遵循[平台愿景](10-platform-vision.md)。本版将企业投后风险管理作为首个业务场景。以下为目标需求，业务收益尚待试点验证。后文保留原有技术设计与学习资料，业务验收以本节为准。

## 业务目标与首期范围

**让投资管理部在季度评审前回答三个问题：哪些被投企业需要优先处理，风险可能沿哪些担保关系影响其他企业，哪些事项需要谁在何时做出决定？**

投后经理需要从财报、投资台账、担保记录、制度和历次会议纪要中核对同一批企业。材料分散使核对耗时，报告期、行业例外或制度版本混用可能导致误报，逐家审阅又容易漏掉企业之间的风险传导。会议结束后，还需要有人跟进补件、复核和专项分析。

首期以一次集团季度投后评审为业务单元，交付一份**可复核的风险清单、一份关联担保说明和一份待办清单**。平台同时服务负责落地的 AI 应用团队，让他们能把业务部门确认的口径、证据要求和典型错例复用于下一季度，并验证调整后是否减少了误报和漏报。

### 谁使用，做什么决定

| 使用者 | 要解决的问题 | 拿到结果后采取的行动 |
| --- | --- | --- |
| 投后经理 | 本季度先查谁，哪些材料还缺失 | 确认排查范围，核实异常，向指定企业补件 |
| 财务与法务复核人 | 数值是否属于同一家企业、同一期间，谁承担担保责任 | 核对财报和担保原件，确认或退回争议项 |
| 投资管理部负责人 | 哪些企业需要专项分析，哪些纳入持续关注 | 确认风险分级，指定负责人和期限，决定是否提请审批 |
| AI 应用交付团队 | 制度或业务范围变化后，已有判断是否仍可靠 | 与业务人员复核错例，比较新旧结果，决定是否启用新口径 |

### 首期必须满足的业务需求

| 编号 | 业务需求 | 可验收的结果 |
| --- | --- | --- |
| BR-01 | 确认排查范围，防止漏查 | 按集团、报告期及适用制度列出应查企业，区分已核实、待补件和不适用，说明排除理由。企业清单与台账可逐项核对。 |
| BR-02 | 区分立即处理与持续关注 | 每家企业列明建议等级、触发条件、关键数值、适用条款及原文出处。标明报告期和行业例外。多项条件同时成立时保留各项依据。 |
| BR-03 | 识别单家财报看不到的关联风险 | 列明担保方、被担保方、金额和台账编号。说明哪些企业可能承担代偿责任、哪条关系仍待核实。不得把潜在风险写成已发生损失。 |
| BR-04 | 在证据不足时给出可执行的下一步 | 缺少关键数据、材料互相矛盾或制度适用性不明时，列出争议内容、影响范围、所需材料和复核角色。保留其他有独立依据的结论。 |
| BR-05 | 将评审决定落实到人 | 每项任务列明企业、事项、责任人、截止依据、期限和办理状态。区分系统建议与人工决定。退回时记录原因，补件后可重新复核并查看变更。 |
| BR-06 | 支持下一季度复查 | 区分新增风险、持续风险、已解除风险和未完成事项。缺少历史材料时明确无法比较，不把缺报当成风险解除。 |

### 业务流程与权限边界

1. **会前排查**。投后经理确认企业范围、报告期与材料截止日。系统先列出缺件和冲突，再生成有证据支持的风险清单。
2. **会中复核**。财务核对数字和口径，法务核对担保方向及责任。负责人可以确认、退回或暂缓认定，并记录依据。对已触发的期限应提示起算点和可能逾期的事项。
3. **会后跟进**。投后经理按责任人和期限跟进专项分析、补件及复核，完成时附上处理结果。下期评审首先检查上期遗留事项。

首期仅使用虚构材料开展内部辅助分析。正式预警、对外通知和投资处置由有权人员决定。演示仅记录模拟审批，不发送通知、不执行资金或股权操作。暂不覆盖实时市场监控和自动投资决策。

### 首期业务验收案例

使用仓库中的[虚构投资管理办法](../backend/examples/enterprise_risk/documents/04-chenxi-policy-investment.md)、[担保台账](../backend/examples/enterprise_risk/documents/09-group-guarantee-ledger.md)及同期财报。先根据会前材料形成判断，再用[季度会议纪要](../backend/examples/enterprise_risk/documents/10-quarterly-post-investment-minutes.md)复核，避免直接从纪要抄取认定结果。

| 场景 | 业务人员应能核实的结果 |
| --- | --- |
| 确定专项分析名单 | 晨曦新能源和云岭新材料资产负债率分别为 78.0% 和 78.4%，均超过示例制度的 75% 预警线。列出财报出处和第五条依据。单季度收入下降不能单独证明连续两季度下降。 |
| 识别重点关注与行业例外 | 晨曦生物医药的 66.4% 对应重点关注。晨曦融资租赁需按金融行业口径核实，缺少行业标准时说明缺口。 |
| 核实担保传导 | 从 GR-001 和 GR-002 还原晨曦新能源为晨曦精密制造担保 2,000 万元、后者为云岭新材料担保 3,500 万元。能解释云岭违约时首先涉及谁，并区分直接担保和间接影响。 |
| 检验错报与漏报 | 用另一家企业的同值财报替换原件时，不采信该数值。撤去一条担保记录且无其他佐证时，标记链条待核实。缺报企业仍保留在排查范围内。 |
| 核对期限与跟进 | 示例制度第七条以季度结束后 10 个工作日为专项报告期限。会议纪要另有“10 个工作日内”表述，须提示负责人核对起算点，不能自动顺延。退回补件后能查看原决定及复核结果。 |

### 如何判断业务价值

试点采用同一批材料和相同截止日，分别记录人工流程与系统辅助流程。由业务复核人独立确认应查名单、风险等级和担保事实，保留分歧记录。下列指标先测基线，再由业务负责人确定上线目标。

| 业务目标 | 衡量方式 |
| --- | --- |
| 减少会前准备时间 | 从收到同批材料到形成可提交清单的人工工时，包含复核和返工 |
| 减少误报与漏报 | 分别记录错列高风险的企业数、漏列高风险的企业数及待核实企业数，与复核名单逐家对照 |
| 提高结论可核查性 | 抽查结论中能核实企业、期间、数值和适用依据的比例，单列来源错误案例 |
| 减少关联风险遗漏 | 与人工核定的担保清单对照，统计遗漏关系、方向错误及金额错误 |
| 推动事项按期完成 | 到期事项中按期完成且有处理凭证的比例，另列逾期、无责任人及期限不明确的事项 |

**首期验收底线**：上述示例中的两家高风险企业不得漏列，缺少证据不得判定安全，担保方向不得颠倒，未经人工确认不得产生正式处置。仅凭检索或模型评分不能认定业务验收通过。

---

## 〇、开发原则（技术设计与学习目标）

**本体是知识的语义基础，RAG 是知识获取机制，Agent 是任务执行机制，Evaluation 是可靠性保障机制。** 四者是一个完整的技术体系，不是四个孤立模块。

项目目标不是证明会调用大模型 API，而是证明：

1. 能设计完整的 AI 应用架构，而不只是几个 AI 功能
2. 理解 LLM、RAG、GraphRAG、Agent 的底层工作机制
3. 能解决幻觉、上下文污染、工具调用失败、任务中断、推理不可解释等问题
4. 能把前端、后端、数据层、模型层、Agent Runtime 和工程化体系完整落地
5. 能独立完成一个有真实业务场景、可部署、可评测、可演示的 AI 产品

核心理念：**将非结构化数据、结构化数据和业务规则转化为可计算的知识资产，再通过 RAG、知识推理和 Agent 实现复杂任务的规划与执行。**

## 一、总体技术架构

### 1.1 逻辑架构

```plaintext
┌───────────────────────────────────────────────┐
│                 Frontend                      │
│ React + TypeScript + Ant Design               │
│ Dashboard / Ontology Studio / RAG Playground  │
│ Agent Studio / Evaluation / Trace Viewer      │
└──────────────────────┬────────────────────────┘
                       │ REST / SSE / WebSocket
┌──────────────────────▼────────────────────────┐
│              API Gateway / BFF                │
│             FastAPI + Authentication          │
├───────────────────────────────────────────────┤
│                Application Layer              │
│ Knowledge Hub    Ontology Studio              │
│ RAG Engine       Agent Studio                 │
│ Reasoning Engine Evaluation Center            │
├───────────────────────────────────────────────┤
│                  AI Runtime                   │
│ LLM Gateway      Model Router                 │
│ Retrieval Engine Agent Runtime                │
│ MCP Runtime      Workflow Engine              │
│ Memory Manager   Context Manager              │
├───────────────────────────────────────────────┤
│                Knowledge Layer                │
│ PostgreSQL      pgvector                      │
│ Neo4j           Redis                         │
│ Object Storage  Full-text Index               │
├───────────────────────────────────────────────┤
│               Infrastructure                  │
│ Docker / Celery / Message Queue               │
│ Langfuse / OpenTelemetry / Prometheus         │
└───────────────────────────────────────────────┘

横向支撑：Security & Governance · Evaluation & Observability
```

### 1.2 架构选择：模块化单体

第一版不做微服务。一个人开发，要表现高级工程能力，最好的方式是：

- 模块化单体（Modular Monolith）
- AI Runtime 作为独立 Python 模块
- Agent 执行采用独立 Worker
- 模型调用统一通过 LLM Gateway
- 数据访问层保持清晰边界
- 后期根据负载和部署需求再拆分服务

### 1.3 六大核心子系统

| 子系统 | 核心职责 | 关键技术 |
| --- | --- | --- |
| Knowledge Hub | 数据采集与知识加工 | ETL、OCR、Embedding |
| Ontology Studio | 本体建模与语义治理 | Ontology、Graph |
| RAG Engine | 多路检索与上下文构建 | Hybrid RAG、GraphRAG |
| Agent Studio | 智能体创建与运行 | LangGraph、MCP |
| Reasoning Engine | 知识推理与决策 | Rules、Graph Traversal |
| Evaluation Center | AI 评测与观测 | Ragas、Langfuse |

## 二、技术选型

不把几十个框架塞进来。形成一套主技术栈，并明确每项技术解决什么问题。

| 领域 | 推荐技术 | 选择原因 |
| --- | --- | --- |
| 前端 | React 19 + TypeScript | 复杂平台 UI |
| UI | Ant Design 5 | 企业级交互 |
| 图编辑 | React Flow | 本体图、Agent 工作流 |
| 图表 | ECharts | 统计和可视化 |
| 后端 | Python + FastAPI | AI 工程生态 |
| ORM | SQLAlchemy 2 | 数据建模 |
| 数据校验 | Pydantic 2 | Schema 和结构化输出 |
| 主数据库 | PostgreSQL | 业务数据、模型元数据 |
| 向量库 | pgvector | 向量存储与混合检索 |
| 图数据库 | Neo4j | 实体关系和图遍历 |
| 缓存 | Redis | 会话、缓存、任务状态 |
| 对象存储 | MinIO | 文件与原始文档 |
| Agent | LangGraph | 有状态 Agent 编排 |
| LLM 接入 | LiteLLM | 模型统一调用 |
| Embedding | BGE-M3 | 多语言向量检索 |
| Reranker | BGE Reranker | 检索结果重排序 |
| 文档解析 | Docling | 文档结构与版面解析 |
| 异步任务 | Celery | 后台任务 |
| 实时通信 | SSE | Agent 执行事件 |
| 评测 | Ragas + DeepEval | RAG 与生成评测 |
| 观测 | Langfuse | Trace、Token、成本 |
| 部署 | Docker Compose | 一键部署 |

模型层国内模型优先：Qwen（通用、结构化输出、工具调用）、DeepSeek（复杂推理和代码任务）、BGE-M3、BGE Reranker。**模型接入采用可替换架构，业务代码不绑定模型厂商。**

### 2.1 为什么需要模型网关

业务模块不直接调用模型 API。LLM Gateway 包含：

```plaintext
业务模块 → LLM Gateway
             ├── Model Router（Qwen / DeepSeek / 其他兼容模型）
             ├── Prompt Manager
             ├── Token Counter
             ├── Retry & Timeout
             ├── Fallback
             ├── Structured Output
             └── Cost Tracking
```

核心设计：按任务类型路由模型；按模型能力选择支持工具调用的模型；按上下文长度选择模型；超时、限流、失败重试；记录 Token 用量和成本；模型降级；统一管理 Prompt 版本。

**面试要能回答：为什么不能在每个业务模块里直接写模型调用代码？**

## 三、六大子系统功能拆分

### 3.1 Knowledge Hub：知识资产中心

目标：让任何来源的数据都能进入知识处理流水线。

| 一级功能 | 二级功能 | 具体能力 |
| --- | --- | --- |
| 数据源管理 | 数据源清单 | 文件、数据库、网页、API |
| 文档管理 | 文档列表 | 上传、预览、分类、版本 |
| 文档解析 | 解析任务 | OCR、表格、段落、标题提取 |
| 文档切分 | Chunk 管理 | 固定长度、语义切分、父子切分 |
| 知识抽取 | 信息提取 | 实体、关系、属性、事件 |
| 向量管理 | Embedding | 向量生成、更新、删除 |
| 数据治理 | 质量检测 | 空值、重复、异常、来源检查 |
| 任务管理 | Pipeline | 任务状态、重试、失败处理 |

文档处理流水线：

```plaintext
Document Upload → File Validation → Document Parsing → Structure Recognition
      → Semantic Chunking ─┬→ Embedding        → Vector Store ─┐
                          └→ Entity Extraction → Ontology Mapping ─┴→ Knowledge Index → Quality Check
```

保留原始文档的页码、段落位置、表格位置、文件版本，使 RAG 引用能定位到 PDF 原文。

**技术亮点**：Docling 的结构化文档表示、HybridChunker、表格理解和来源位置追踪。

### 3.2 Ontology Studio：AI 本体建模中心

核心差异化模块。不局限于实体、关系两个层面，要设计成**可计算的领域知识模型**。

| 一级功能 | 二级功能 | 核心能力 |
| --- | --- | --- |
| 模型资产库 | 模型清单 | 创建、导入、导出 |
| 概念管理 | 概念树 | Class、继承、定义 |
| 属性管理 | 属性定义 | Data Property、Object Property |
| 语义管理 | 术语管理 | 别名、同义词、定义 |
| 关系管理 | 关系编辑器 | 关系类型、方向、基数 |
| 约束管理 | 约束配置 | 类型、基数、范围、完整性 |
| 规则管理 | 规则中心 | 条件、表达式、执行结果 |
| 实例管理 | 实例数据 | 创建、查询、校验 |
| 映射管理 | 数据映射 | 表字段映射本体属性 |
| 模型治理 | 版本审核 | Diff、审核、发布、回滚 |
| AI 建模 | 自动建模 | 文档抽取、Schema 生成 |

统一本体元模型：

```plaintext
Ontology
  ├── OntologyVersion
  ├── Concept ── Attribute · SemanticDefinition · Inheritance
  ├── Relation ── Domain · Range · Cardinality · InverseRelation
  ├── Constraint ── TypeConstraint · CardinalityConstraint · ValueConstraint · IntegrityConstraint
  ├── Rule ── Condition · Expression · Action · Priority
  ├── Evidence ── SourceDocument · SourceLocation · Confidence
  └── Instance ── Attributes · Relationships
```

**两套互补的约束机制**：

1. **语义约束**：采用 SHACL 思路验证图数据。例如某类企业必须有企业名称；指标必须在有效范围内；关系的起点和终点必须属于指定概念类型。参考 [W3C SHACL](https://www.w3.org/TR/shacl/)。
2. **业务规则**：结构化表达式 + 规则执行器。

```json
{
  "rule_code": "FINANCIAL_RISK_001",
  "name": "资产负债率预警",
  "when": { "field": "debt_ratio", "operator": ">", "value": 0.75 },
  "then": { "risk_level": "HIGH", "action": "CREATE_WARNING" }
}
```

实际系统必须考虑指标单位、适用范围、生效时间、数据质量、规则版本，不能只靠一个 JSON 条件。

**AI 自动建模工作流**：

```plaintext
上传领域文档 → LLM 文档分析 → 概念与术语抽取 → 关系与属性抽取 → 约束与规则候选生成
  → Schema Validation → Ontology Consistency Check → 人工审核 → 模型发布
```

高级能力：结构化输出、Pydantic Schema 验证、实体消歧、本体冲突检测、模型版本 Diff、审核记录、证据追溯。

**AI 只能生成候选模型，不能直接覆盖正式模型。**

### 3.3 RAG Engine：智能知识检索中心

把 RAG 做成独立的检索引擎，而不是聊天接口里的一段向量查询。

| 功能 | 技术实现 |
| --- | --- |
| 检索配置 | Retrieval Profile |
| 向量检索 | pgvector |
| 全文检索 | PostgreSQL tsvector / BM25 |
| 混合检索 | RRF 融合 |
| 查询改写 | LLM Query Rewrite |
| 多路召回 | Multi-Query |
| 重排序 | BGE Reranker |
| 图谱检索 | Neo4j Traversal |
| 上下文构建 | Context Builder |
| 答案生成 | LLM |
| 证据溯源 | Citation Resolver |
| 检索评测 | Recall\@K、MRR、NDCG |

自己实现简化版检索链路，不全部交给框架：

```python
async def retrieve(query, profile):
    rewritten = await query_rewriter.rewrite(query)
    dense_results = await vector_search.search(rewritten, top_k=profile.dense_top_k)
    sparse_results = await keyword_search.search(rewritten, top_k=profile.sparse_top_k)
    graph_results = await graph_search.search(rewritten, top_k=profile.graph_top_k)
    fused = rrf_fusion(dense_results, sparse_results, graph_results)
    reranked = await reranker.rank(query, fused)
    return context_builder.build(query=query, documents=reranked)
```

要能解释每个环节为什么存在、解决什么问题、如何评测。

**RAG 对比实验**——四种策略在同一测试集上对比：

1. 普通 Vector RAG
2. Hybrid RAG
3. Hybrid RAG + Reranker
4. Ontology-enhanced GraphRAG

指标：Recall\@5、MRR\@10、NDCG\@10、答案忠实度、引用准确率、响应延迟。

注：原文称 Microsoft GraphRAG 项目「目前主要处于维护模式」（待核实）。无论如何，借鉴其实体关系抽取、社区摘要、Global/Local Search 思路，自行实现适合本体的 Graph Retrieval，不把其作为不可替换的核心依赖。

### 3.4 Agent Studio：智能体开发与运行中心

把 Agent 当成可配置、可运行、可观测、可管理的系统，而不只是聊天界面。

| 一级功能 | 二级功能 | 实现能力 |
| --- | --- | --- |
| Agent 管理 | Agent 列表 | 创建、编辑、发布 |
| Agent 配置 | 基础配置 | 模型、Prompt、参数 |
| 工具管理 | Tool Registry | 工具注册与授权 |
| MCP 管理 | MCP Server | 服务发现、调用 |
| Skills 管理 | Skill Registry | 技能定义、加载 |
| 工作流管理 | Workflow Builder | 节点、边、条件 |
| 记忆管理 | Memory | 短期、长期记忆 |
| 任务管理 | Run Manager | 创建、暂停、恢复 |
| 多 Agent | Agent Team | 分工、协作、汇总 |
| 安全控制 | Approval | 人工审批、权限控制 |
| 执行观测 | Trace Viewer | 节点、耗时、工具输出 |

Agent Runtime 核心架构：

```plaintext
User Request → Intent Router → Task Planner → State Manager
   ┌──────────────┼──────────────┐
Research Agent  Ontology Agent  Analysis Agent
   │              │              │
 RAG Tool      Graph Tool     SQL Tool
   └──────────────┼──────────────┘
                  ▼
           Result Validator ─┬→ Approved → Final Output
                            └→ Rejected → Retry
```

**LangGraph 要深入掌握**：State Schema、Reducer、Conditional Edges、Checkpoint、Interrupt、Resume、Retry、Subgraph、Parallel Execution、Streaming、Human-in-the-Loop。参考 [LangGraph 官方文档](https://docs.langchain.com/oss/python/langgraph/overview)。

**任务中断与恢复**：Agent 分析完风险后需要审批，用户离开页面，过一段时间回来继续。系统必须：

1. 保存当前 State
2. 保存执行节点
3. 保存任务上下文
4. 等待人工审批
5. 恢复执行
6. 避免已完成的工具操作重复执行

**MCP 与 Skills**：

- MCP：定义 Agent 可以通过什么协议访问工具和资源
- Skill：定义 Agent 应如何完成某类任务，包括方法、约束和工作规范；不是简单的 Prompt 文件，要有适用场景、输入输出约定和执行边界

自建 MCP Server 工具：

```plaintext
ontology.search_concepts / ontology.get_relationships / ontology.validate_instance
knowledge.search_documents / knowledge.get_evidence
analytics.query_financial_metrics / analytics.analyze_risk
report.generate_report
```

Skills：

```plaintext
skills/
  financial-analysis/  SKILL.md · examples/ · references/
  ontology-modeling/   SKILL.md · examples/ · references/
  report-generation/   SKILL.md · templates/
```

### 3.5 Reasoning Engine：推理与决策中心

展示 LLM 与确定性计算系统如何协作。四种推理机制：

| 推理类型 | 技术 | 示例 |
| --- | --- | --- |
| 关系推理 | Graph Traversal | 企业投资关系 |
| 规则推理 | Rule Engine | 财务指标风险判定 |
| 约束推理 | SHACL / Validation | 本体一致性检查 |
| LLM 推理 | LLM + Evidence | 综合风险分析 |

**核心原则：能用代码确定计算的事情，不要让大模型猜。** 指标计算、同比、阈值判断、关系路径查询由确定性组件完成。LLM 负责理解复杂问题、选择分析策略、组织多源证据、解释结果、生成报告。

```plaintext
User Question → Intent Understanding → Reasoning Planner
   ├── Ontology Query ── Graph Traversal ── Rule Engine ── SQL Analytics ── RAG Retrieval
   → Evidence Collection → LLM Synthesis → Result Validation → Explainable Answer
```

### 3.6 Evaluation Center：AI 质量评测中心

| 评测对象 | 指标 |
| --- | --- |
| Retrieval | Recall\@K、MRR、NDCG |
| Generation | Faithfulness、Relevance、Citation Accuracy |
| Agent | Task Success Rate、Tool Success Rate、Retry Rate |
| System | P50/P95 Latency、Token Cost、Error Rate |

评测资产结构：

```plaintext
evaluation/
  datasets/     ontology_qa.jsonl · rag_qa.jsonl · graph_reasoning.jsonl · agent_tasks.jsonl
  evaluators/   retrieval_evaluator.py · answer_evaluator.py · agent_evaluator.py · ontology_evaluator.py
  experiments/  vector_rag_v1.yaml · hybrid_rag_v2.yaml · graph_rag_v3.yaml
```

实验管理页面：实验版本、模型版本、Prompt 版本、检索配置、数据集版本、指标变化、错误样本分析。Langfuse Trace 记录 Prompt、模型响应、Token、耗时、工具调用和检索过程。

## 四、数据库设计

PostgreSQL + pgvector + Neo4j。不为了数量滥用数据库，每个库职责明确。

| 存储 | 职责 |
| --- | --- |
| PostgreSQL | 业务数据、本体元数据、任务、用户、规则、评测结果（权威来源） |
| Neo4j | 知识实体、图关系、路径查询、社区结构（图查询投影） |
| pgvector | 文档 Chunk、Embedding、语义检索 |
| MinIO | 原始文档、解析文件、导出报告 |
| Redis | 缓存、短期状态、任务通知、分布式锁 |

### 4.1 PostgreSQL 核心表（按领域拆分 Schema）

| Schema | 主要数据表 |
| --- | --- |
| iam | user、role、permission |
| knowledge | data_source、document、document_version、document_chunk |
| ontology | ontology、ontology_version、concept、attribute、relation、constraint、rule、ontology_instance、semantic_term |
| graph | entity_mapping、graph_sync_task、evidence |
| rag | retrieval_profile、retrieval_log、retrieval_result |
| agent | agent、agent_version、tool、skill、workflow、agent_run、agent_checkpoint、agent_event、memory |
| evaluation | dataset、dataset_item、experiment、evaluation_result |
| observability | model_call、token_usage、system_event |

LangGraph 的 Checkpoint 使用它自己的 Checkpointer；任务业务表只保存关联 ID 和必要运行状态，不重新发明 Checkpoint 协议。

### 4.2 四条设计原则

1. **模型版本不可变**：已发布的 Ontology Version 不直接修改，修改产生新版本，便于回滚和复现。
2. **证据必须可追溯**：每个自动抽取的概念、关系、规则都要有 Evidence（source_document_id、source_version_id、page_number、chunk_id、source_text、extraction_method、confidence、reviewed_status）。
3. **知识图谱要有同步机制**：PostgreSQL 是权威来源，Neo4j 是投影，用 Outbox Pattern 同步：

   ```plaintext
   PostgreSQL Transaction ─┬→ Update Business Data
                           └→ Insert Outbox Event → Worker → Neo4j Sync → Mark Published
   ```

   实现幂等消费、失败重试、死信记录和重建索引。
4. **审计信息统一**：created_at、updated_at、created_by、updated_by、version、status。

## 五、工程目录结构

前后端分离，放在同一个 Monorepo。

```plaintext
cognigraph/
├── apps/
│   ├── web/      src/{app, pages, features/{knowledge,ontology,rag,agent,reasoning,evaluation}, components, services, stores}
│   └── api/      app/{api, core, modules/{…}, infrastructure, main.py}
├── ai-runtime/   llm · retrieval · ontology · reasoning · agents · mcp · memory · evaluation
├── workers/      document_worker · embedding_worker · graph_sync_worker · agent_worker
├── packages/     contracts · shared-types · sdk
├── evaluation/   datasets · experiments · reports
├── deploy/       docker · nginx · compose.yaml
└── docs/         architecture · database · adr · api · interview
```

维护 `docs/adr/`（见 [06-decisions.md](06-decisions.md)），例如：为什么模块化单体；为什么 PostgreSQL + Neo4j；为什么 LangGraph；为什么 Hybrid RAG；为什么 SSE；如何保证工具调用安全；如何实现图谱最终一致性。每个 ADR 记录背景、候选方案、对比、选择、权衡。

> **与当前实现的差异**：当前代码采用 `backend/`（app/ 按层分包）+ `frontend/` 的简单结构，已满足模块化单体。是否迁移到 `apps/ · ai-runtime/ · workers/` 布局，以及是否引入 MinIO、Docling、登录与权限，留到阶段 1 收尾时决定。

## 六、14 周开发计划

从 2026 年 12 月底到 2027 年 3 月底。建议每周投入 20～30 小时；时间不足时压缩功能，不牺牲核心质量。

| 周 | 主题 |
| --- | --- |
| W1–W2 | 工程基础与架构 |
| W3–W4 | 本体建模中心 |
| W5–W6 | 高级 RAG 引擎 |
| W7–W9 | Agent Runtime |
| W10–W11 | 推理与评测 |
| W12–W14 | 系统集成与面试 |

### W1 工程基础与项目骨架

任务：Monorepo；React + TS 前端；FastAPI 后端；PostgreSQL/Redis/Neo4j/MinIO 容器；SQLAlchemy 2；Alembic；登录与权限基础；API 统一异常处理；结构化日志；Docker Compose。
交付：登录页、系统首页、基础菜单、健康检查接口、一键启动环境。
学习重点：Python 异步、FastAPI 生命周期、SQLAlchemy Session、Docker 网络与数据卷、模块化单体。

### W2 LLM Gateway 与基础设施

任务：接入 Qwen、DeepSeek；统一 LLM 接口；模型配置；Prompt 模板管理；Token 统计；超时重试；模型降级；SSE 流式输出；Langfuse Trace。
交付：模型测试工作台——切换模型、调整参数、测试 Prompt、查看调用记录与 Token 消耗。
**本周要回答：为什么不能在每个业务模块里直接写模型调用代码？**

### W3 本体建模数据模型

任务：Ontology 元模型、Concept、Attribute、Relation、SemanticDefinition、Constraint、Rule、Instance、Evidence、OntologyVersion。
前端：模型清单、概念树、属性编辑器、关系管理、约束配置。
交付：能手动创建、编辑、保存一套完整本体模型。

### W4 AI 自动建模

任务：上传领域文档；LLM 概念/属性/关系抽取；术语消歧；结构化输出；Pydantic 校验；SHACL 风格约束验证；冲突检测；模型 Diff；人工审核与发布。
交付：上传一份企业管理制度，自动生成本体候选模型，审核后正式发布。

### W5 RAG 基础检索

任务：Docling 解析；Chunk 切分；Embedding；pgvector；Metadata Filtering；向量检索；引用溯源；RAG Chat。
交付：可上传文档并进行知识问答的 RAG 系统。

### W6 高级 RAG + GraphRAG

任务：全文检索；Hybrid Search；RRF；Query Rewrite；Multi-Query；BGE Reranker；图谱实体抽取；Neo4j 入库；多跳检索；本体约束过滤；GraphRAG 实验。
交付：四种检索策略可配置，展示召回、重排、图谱关系与答案。**里程碑：第一组 RAG 对比实验数据。**

### W7 Agent Runtime 基础

任务：LangGraph StateGraph；State Schema；Node/Edge；Conditional Edge；Planner；Tool Calling；事件流；Run 状态管理。
交付：能规划任务、调用工具并返回执行过程的 Agent。

### W8 MCP + Skills + Memory

任务：MCP Server；注册本体查询、知识检索、数据库查询工具；Skill Registry 与动态加载；短期/长期记忆；上下文压缩。
交付：可通过 MCP 调用本体、知识检索、数据库能力的 Agent。

### W9 Multi-Agent + Human-in-the-Loop

任务：Research / Ontology / Analysis Agent；Supervisor；子图工作流；并行执行；人工审批；Checkpoint；Resume；执行幂等；错误重试。
交付：完整的多 Agent 任务执行系统。
**不要为炫技强行 Multi-Agent。单 Agent + 工具能完成的任务就不要加 Agent。**

### W10 推理引擎

任务：图路径查询；规则执行器；约束验证；财务指标计算；风险传导分析；证据聚合；LLM 解释生成；推理过程追踪。
交付：能根据企业经营数据和业务知识分析风险的推理系统。

### W11 AI Evaluation

任务：测试数据集；RAG 检索评测；答案质量评测；Agent 任务成功率；工具调用成功率；本体一致性评测；Langfuse Trace；错误样本分析；模型与 Prompt 版本对比。
交付：能展示不同版本效果变化的评测中心。

### W12 完整业务场景集成

只做一个主场景——**投资企业智能风险分析**：导入经营数据与管理制度 → 自动生成本体 → 生成知识图谱 → 计算财务指标 → 触发风险规则 → Agent 多维度分析 → 生成风险报告（附证据与推理路径）。
交付：从数据导入到报告生成的完整闭环。

### W13 系统优化与部署

任务：Docker 一键部署；API 权限；上传安全；Agent 工具白名单；Prompt Injection 防护；SQL 权限限制；限流超时；异常恢复；数据备份；P95 延迟测试；核心接口自动化测试。
交付：可在新环境独立部署、稳定演示的系统。

### W14 技术作品集与面试准备

任务：完整 README；架构图；ER 图；Agent 执行流程图；RAG 对比实验报告；核心 ADR；演示视频；技术博客；简历项目描述；模拟面试。

## 七、三个技术演示场景（支撑首期业务需求）

用同一套知识资产做三个不同层次的场景，而不是一堆零散 Demo。

| 场景 | 输入 | 系统行为 | 考察能力 |
| --- | --- | --- | --- |
| A · AI 自动本体建模 | 上传企业投资管理制度 | 识别概念 → 属性 → 关系 → 约束 → 规则候选 → 关联证据 → 一致性校验 → 发布 | Prompt Engineering、Structured Output、Knowledge Extraction、Entity Resolution、Ontology Modeling、Schema Validation |
| B · 本体增强 RAG | 「某投资企业最近经营状况如何？其经营变化可能对现金流和偿债能力产生什么影响？」 | 识别业务概念 → 查询本体 → 检索财务数据与经营报告 → 图谱关联 → 多跳检索 → 重排 → 生成 → 展示证据与推理路径 | Hybrid Retrieval、GraphRAG、Context Engineering、Reranking、Evidence Grounding、Explainable AI |
| C · 多 Agent 智能任务执行 | 「分析这家企业的经营风险，生成风险报告，列出管理层需重点关注的事项。」 | 见下表 | Agent Planning、LangGraph、MCP、Multi-Agent、Memory、HITL、Checkpoint、Tool Security |

场景 C 的 Agent 分工：

| Agent | 执行任务 |
| --- | --- |
| Supervisor | 任务规划与协调 |
| Research Agent | 搜索文档和经营信息 |
| Ontology Agent | 查询概念、关系和规则 |
| Finance Agent | 财务指标分析 |
| Risk Agent | 风险综合判断 |
| Report Agent | 报告生成 |

涉及外部写入、正式风险预警等操作必须经过人工审批。

## 八、面试必须掌握的 12 个问题

| 方向 | 问题 |
| --- | --- |
| LLM | Transformer 的 Attention 机制是什么？ |
| LLM | Temperature、Top-P、上下文窗口分别有什么作用？ |
| RAG | 为什么向量检索会召回不相关内容？ |
| RAG | 如何解决 Chunk 切分导致的上下文丢失？ |
| RAG | RRF 为什么能融合不同检索结果？ |
| GraphRAG | 图检索相比向量检索解决了什么问题？ |
| Ontology | 本体与知识图谱有什么区别？ |
| Ontology | 如何保证本体一致性和版本兼容？ |
| Agent | ReAct 与 Plan-and-Execute 有什么区别？ |
| Agent | 为什么 LangGraph 需要 State 和 Checkpoint？ |
| Agent | 如何避免 Agent 无限循环和重复执行工具？ |
| System Design | 如何保证 PostgreSQL 与 Neo4j 的最终一致性？ |

四个系统设计问题：

1. 模型服务超时，Agent 如何恢复？
2. 工具返回错误，Agent 如何判断重试还是终止？
3. 检索结果互相矛盾，如何判断证据可信度？
4. 任务运行几十分钟，如何管理任务状态、权限和资源？

**答案必须能从自己的代码里找到对应实现。**

## 九、五个技术创新点

把项目从「技术集成」提升到「有自己设计思想的工程系统」。

1. **Ontology-aware Retrieval**：利用本体做检索约束。例如「企业偿债风险」→ 短期偿债能力（流动比率、速动比率）/ 长期偿债能力（资产负债率、利息保障倍数），据此扩展检索词、过滤无关文档、补充关系路径。
2. **Agent Context Engineering**：统一上下文管理器（System / User / Task / Ontology / Retrieved Evidence / Memory / Tool Results），研究 Token Budget、压缩、优先级和证据去重。
3. **可验证的 Agent 执行**：Tool Execution Guard——参数 Schema 验证、权限验证、范围检查、超时、幂等控制、结果校验、高风险操作审批。**Agent 提出的行动不等于系统必须执行的行动。**
4. **自适应 RAG 路由**：

   | 问题类型 | 检索方式 |
   | --- | --- |
   | 概念定义 | Vector Search |
   | 具体事实 | Hybrid Search |
   | 实体关系 | Graph Search |
   | 多文档综合分析 | GraphRAG |
   | 结构化指标查询 | SQL |
   | 复杂问题 | 多路检索 |

   先用规则路由，后续研究 LLM Router 和基于评测结果的自适应路由。
5. **AI 系统持续改进闭环**：用户问题 → Agent 执行 → 结果评测 → 错误归因（检索 / Prompt / 本体 / 工具 / 模型）→ 针对性优化 → 新版本评测。

## 十、验收标准

不以「完成多少页面」为标准，以工程质量和技术验证为标准。下表是**目标值，未经测试不得写进简历**。

| 维度 | 目标 |
| --- | --- |
| 本体建模 | 完成模型创建、审核、发布 |
| 语义校验 | 核心约束测试通过率 100% |
| 文档解析 | 支持 PDF、DOCX、XLSX |
| RAG | 支持四种检索策略 |
| 检索评测 | 至少 100 条测试问题 |
| Agent | 至少 3 个实际协作角色 |
| MCP | 至少 5 个可用工具 |
| 任务恢复 | 中断后可恢复执行 |
| 评测 | 至少 30 条 Agent 任务测试 |
| 观测 | 能追踪完整模型与工具调用链 |
| 部署 | Docker Compose 一键启动 |
| 测试 | 核心业务逻辑有自动化测试 |

保留对照组：Baseline RAG、Hybrid RAG、Hybrid + Reranker、Ontology-enhanced RAG。记录真实的 Recall\@K、MRR、忠实度、延迟和成本，**不为展示而人为制造提升数据**。

## 十一、开发优先级

| 级别 | 内容 |
| --- | --- |
| P0 必须做扎实 | Ontology 元模型与 AI 自动建模；Hybrid RAG + Reranker；LangGraph Agent Runtime；MCP 工具调用；Checkpoint / Resume；RAG / Agent Evaluation；完整业务 Demo |
| P1 尽量完成 | GraphRAG；Multi-Agent；Skills；Memory；模型动态路由；Langfuse 全链路观测；本体版本管理 |
| P2 有时间再做 | A2A；多模态 RAG；Agent Sandbox；多租户商业化；自定义 Agent DSL；模型微调 |

核心闭环未完成前，不提前投入 A2A、微调、复杂多模态、分布式微服务。

## 十二、最终作品集与技术定位

交付物：

- GitHub 源代码仓库：前后端代码、Docker 部署、数据库迁移、自动化测试
- 技术架构设计文档：架构、模块设计、ER 图、核心流程
- AI 技术实验报告：RAG 对比实验、Agent 评测、模型成本与性能分析
- 项目演示视频：8～12 分钟，从文档上传到 Agent 完成复杂任务
- 技术博客：本体增强 RAG、Agent Runtime、Checkpoint 恢复、上下文工程
- 面试材料：一页项目介绍、架构图、技术难点、系统设计题、真实实验数据

技术定位：**具备知识工程能力的 AI 应用与 Agent 系统工程师。**

| 能力 | 目标水平 |
| --- | --- |
| React / TypeScript | 独立完成复杂 AI 平台前端 |
| Python / FastAPI | 独立设计完整后端 |
| LLM 原理 | 能解释模型调用、上下文和生成机制 |
| RAG | 能自己设计和优化检索链路 |
| Ontology | 能设计领域知识模型与约束 |
| Agent | 能设计状态机、执行器和恢复机制 |
| MCP | 能设计工具接入和权限体系 |
| 系统设计 | 能解释一致性、并发、可靠性和扩展性 |

> 面试官问「会不会 LangGraph」，回答会，不够；面试官问「不用 LangGraph，你会如何自己设计一个 Agent Runtime」，也能讲清楚——这才是高级工程师和框架使用者的区别。

## 十三、推进顺序与冻结的基本约束

推进顺序：

1. **PRD**（本文）：六大子系统、菜单、页面、功能、用户角色、业务流程
2. **HLD 总体技术架构设计**：模块边界、服务通信、数据流、核心架构决策
3. **数据库详细设计**：PostgreSQL、Neo4j、pgvector 数据模型
4. **API 接口设计**：前后端接口、Agent 事件协议、MCP 工具契约
5. **代码工程初始化**

冻结的基本约束：

- 产品名称：暂定 CogniGraph（可调整）
- 产品形态：可独立部署的 Web AI 平台
- 架构：模块化单体 + 独立 AI Worker
- 前端：React + TypeScript
- 后端：Python + FastAPI
- 数据库：PostgreSQL + pgvector + Neo4j + Redis
- AI 核心：Ontology + Hybrid RAG + GraphRAG + LangGraph
- Agent 协议：MCP，A2A 作为扩展
- 交付目标：2027 年春季面试前形成完整可演示作品

**PRD 尚缺的内容**：菜单架构、页面清单与交互、用户角色。下一步补齐这三部分后冻结 V1.0。
