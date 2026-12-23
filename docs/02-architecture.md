# 02 · 系统架构与技术选型

## 1. 五层技术架构

| 层级 | 名称 | 关键技术 | 解决的问题 |
| --- | --- | --- | --- |
| L5 | Agent 自主执行层 | Agent Runtime · Multi-Agent · MCP · Skills · A2A · Human-in-the-Loop · Sandbox | 规划任务、选择工具、执行操作、检查结果 |
| L4 | 知识推理层 | GraphRAG · Knowledge Graph · Ontology Reasoning · Rule Engine · Text-to-SQL | 跨文档、多跳关系、约束推理 |
| L3 | RAG 增强层 | Hybrid Search · Embedding · Reranker · Query Rewrite · Multi-Query · Context Engineering | 检索准确性、召回率、上下文组织、答案溯源 |
| L2 | 本体与知识工程层 | Ontology · Semantic Mapping · Entity Resolution · Schema Induction · Constraint Validation | 把文档、数据、规则转化为可复用的语义资产 |
| L1 | AI 基础设施层 | LLM Gateway · Model Routing · Prompt Management · Observability · Evaluation | 模型、成本、链路、评测、故障恢复 |

各层依赖方向自上而下：L5 依赖 L4/L3，L4/L3 依赖 L2，全部依赖 L1。

## 2. 技术优先级

| 技术 | 面试价值 | 结论 |
| --- | --- | --- |
| Agent + LangGraph | 极高 | 必做 |
| MCP Server | 极高 | 必做 |
| Ontology + RAG | 极高 | 核心特色 |
| RAG / Agent 自动评测 | 极高 | 必做 |
| GraphRAG | 高 | 必做 |
| Agent Skills | 高 | 必做 |
| 多 Agent 协作 | 高 | 做一个实际案例 |
| 模型动态路由 | 高 | 建议做 |
| Agent 记忆系统 | 高 | 建议做 |
| A2A | 中高 | 做协议演示 |
| 多模态 RAG | 中高 | 选做 |
| Agent Sandbox | 高 | 进阶 |

## 3. 六个子系统设计

### 3.1 知识资产中心（Knowledge Hub）

数据进入系统的入口。

- PDF、Word、Excel、Markdown、网页解析
- OCR 和表格提取
- 文档自动分类和标签提取
- Chunk 切分策略配置
- Embedding 向量化
- 文档版本管理
- 数据源增量同步

演示亮点：上传一份复杂文档，系统自动分析结构、抽取知识，并展示知识入库过程。

### 3.2 AI 本体建模中心（Ontology Studio）

项目最有辨识度的部分，是核心竞争力。不是传统的实体关系图谱编辑器，而是 **AI 辅助建模工作台**。

功能：

- AI 自动识别领域概念
- 自动抽取实体、属性、关系
- 自动生成概念层级
- 语义定义和别名管理
- 关系基数与类型约束
- 业务规则建模
- 数据字段与本体概念映射
- 本体版本管理
- 本体一致性检测
- 人工审核与发布

发布流程：**AI 抽取 → 语义校验 → 约束校验 → 人工审核 → 发布**。

### 3.3 智能知识检索中心（RAG Engine）

至少四种检索模式：

| 模式 | 实现 |
| --- | --- |
| Vector Search | 向量语义检索 |
| Full-text Search | BM25 全文检索 |
| Hybrid Search | 向量 + 关键词融合 |
| GraphRAG | 基于实体关系的图检索 |

增强能力：

- Query Rewrite：查询改写
- Multi-Query：多路查询
- Reranker：相关性重排序
- Parent-Child Retrieval：父子分块检索
- Metadata Filtering：元数据过滤
- Citation：答案证据溯源

检索过程可视化页面：

```
用户提问 → 查询分析 → 检索策略选择 → 多路召回 → 重排序
        → 上下文构建 → LLM 生成 → 证据展示
```

### 3.4 Agent 智能体中心（Agent Studio）

不是一个聊天机器人，而是 **有状态的 Agent Runtime**。

- Agent 创建和配置
- 工具注册与调用
- MCP Server 接入
- Skills 管理
- 长短期记忆
- Planning 任务规划
- ReAct 执行循环
- 多 Agent 协作
- Human-in-the-Loop
- 执行过程回放

用 LangGraph 管理状态和执行流程，而不是完全依赖一个大 Prompt 让模型自行发挥。

三个 Agent：

| Agent | 职责 |
| --- | --- |
| 知识研究 Agent | 检索知识、阅读文档、整理证据 |
| 本体分析 Agent | 分析实体、关系、规则及业务逻辑 |
| 风险分析 Agent | 结合数据和规则，生成风险判断 |

### 3.5 推理与决策中心（Reasoning Engine）

这一层把项目和普通 RAG 拉开差距。

示例问题：

> 某投资企业的经营风险有哪些？如果持续恶化，可能会造成什么后果？

系统执行步骤：

1. 查询该企业的基础信息
2. 检索财务报告和经营总结
3. 获取该企业相关本体实例
4. 找到营收、利润、现金流、负债率之间的语义关系
5. 匹配风险规则
6. 分析风险传播路径
7. 调用 Agent 生成风险分析报告
8. 附上数据来源、规则依据和推理路径

风险传导分析示例（示意性路径，实际判断以真实数据、时间窗口和规则验证为准）：

1. **经营风险**：订单量持续下降
2. **收入风险**：营业收入下降
3. **利润风险**：固定成本无法同步下降，利润空间收窄
4. **现金流风险**：经营性现金流承压
5. **偿债风险**：短期偿债压力增加

### 3.6 AI 评测与可观测中心（Evaluation Center）

很多个人 AI 项目只有功能展示，没有证明 AI 能力是否可靠。本模块补上这块。

评测指标：

- RAG 检索准确率：Recall\@K、MRR、NDCG
- 答案 Faithfulness、答案相关性
- 引用准确率
- Agent 任务完成率、工具调用成功率
- 本体一致性检测通过率
- Token 消耗和请求延迟
- Agent 执行链路追踪

工具：Ragas、DeepEval、Langfuse。

目标：当被问到「如何证明你的 RAG 比普通 RAG 好」时，能拿出实验数据，而不是只靠口头解释。

## 4. 技术选型

原则：技术栈不庞杂，个人可独立完成，同时体现全栈 AI 工程能力。

### 4.1 后端与 AI 技术栈

| 技术 | 用途 |
| --- | --- |
| Python + FastAPI | AI 服务端 |
| LangGraph | Agent 状态机与编排 |
| LangChain | 模型、检索组件集成 |
| Qwen / DeepSeek | 大模型（至少接入两种，支持统一接口、路由和降级） |
| BGE-M3 | Embedding |
| BGE Reranker | 重排序 |
| PostgreSQL + pgvector | 业务数据与向量存储 |
| Neo4j | 知识图谱 |
| Redis | 缓存、会话与任务状态 |
| Celery | 异步任务 |
| LiteLLM | 模型统一接入与路由 |
| MCP | Agent 工具接入 |
| Ragas | RAG 评测 |
| Langfuse | AI 链路观测 |

### 4.2 前端技术栈

| 技术 | 用途 |
| --- | --- |
| React 19 + TypeScript | 前端主体 |
| Vite | 工程构建 |
| Ant Design 5 | 企业级 UI |
| React Flow | 本体和 Agent 流程编辑 |
| ECharts | 数据分析可视化 |
| Zustand | 状态管理 |
| SSE / WebSocket | Agent 实时执行过程 |

### 4.3 工程化与部署

- Docker Compose
- Nginx
- GitHub Actions
- OpenTelemetry
- Prometheus + Grafana（进阶）

## 5. 参考资料

- LangGraph：Agent 工作流与状态管理 — <https://github.com/langchain-ai/langgraph>
- Qwen-Agent：国内模型生态的 Agent 框架 — <https://github.com/QwenLM/Qwen-Agent>
- MCP 官方规范 — <https://modelcontextprotocol.io/>
- Neo4j — <https://github.com/neo4j/neo4j>
- Langfuse — <https://github.com/langfuse/langfuse>
- Ragas — <https://github.com/explodinggradients/ragas>

更多见 [05-tech-radar.md](05-tech-radar.md)。
