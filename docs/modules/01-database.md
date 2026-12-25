# 模块设计 01 · 数据库

> 阶段 1 已落地的表 + 后续各阶段的表规划。完整 Schema 划分见 [../09-prd.md](../09-prd.md) 第四节。

## 1. 已实现

### 阶段 1（迁移 `27ad0edc68e5`）

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `documents` | 入库的原始文档 | filename、file_type、status、text（解析后全文）、category、tags、error |
| `document_chunks` | 切分结果 | document_id、seq、content、page_start、page_end、chunk_kind（window/semantic/parent/child）、parent_id |
| `llm_request_logs` | 每次 Gateway 调用 | task、requested_model、served_model、status、token 用量、latency_ms、attempt_trace |

文档状态机：`uploaded → parsed → chunked → indexed`，任一步失败进入 `failed` 并记录 `error`。

- `indexed` 表示已完成 LLM 分类打标；没有模型密钥时停在 `chunked`，不阻断流程。
- `page_start / page_end` 用于引用定位到原文；纯文本、DOCX 没有页码，为 NULL。
- `attempt_trace` 是 JSON 数组，记录降级过程中每个失败模型的错误与耗时。

### 阶段 2（迁移 `8f2c4a1b7d3e`）

设计详见 [02-ontology.md](02-ontology.md)。

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `ontologies` | 一个领域本体 | name、slug、domain（领域插件标识） |
| `ontology_versions` | 本体版本，draft 可改 / published 只读 | version_label、status、parent_version_id、published_at |
| `evidence` | 证据：候选对象的原文出处 | document_id、chunk_id、page_number、source_text、extraction_method、confidence、review_status |
| `concepts` | 概念（类） | slug、kind、parent_id（继承） |
| `attributes` | 属性，带口径 | concept_id、datatype、unit、required、enum_values、min/max |
| `semantic_terms` | 术语 / 别名 / 口径说明 | concept_id、term、kind、scope_note |
| `relations` | 关系类型 | kind（含 `causal_hypothesis`）、domain_id、range_id、min/max_cardinality、confidence |
| `constraints` | 实例约束（SHACL 思路） | type（required / datatype / range / cardinality / integrity）、concept_id、spec(JSON) |
| `rules` | 业务规则，确定性条件树 | code、when(JSON)、then(JSON)、scope(JSON)、priority |
| `capabilities` | 可执行知识：步骤 DSL | inputs、outputs、steps、depends_on_rules、depends_on_concepts |
| `ontology_instances` | 实例（事实） | concept_id、external_id、attributes(JSON)、valid_from/to |
| `instance_relations` | 实例间关系 | relation_id、source_id、target_id、kind（observed / hypothesis / derived）、confidence |

版本状态机：`draft → published → archived`。所有元素的唯一约束都在 `version_id` 内。

### V0.2 Agent Runtime（迁移 `c3a7e9d21f4b`）

设计详见 [03-agent-runtime.md](03-agent-runtime.md)。

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `agent_runs` | 一次 run 的元信息与最终状态 | run_id、task、status、iteration、final_content、usage(JSON)、config(JSON) |
| `agent_checkpoints` | 每轮结束时的完整状态快照，不覆盖 | run_id+iteration 联合主键、state(JSON)、reason |
| `agent_events` | Runtime 发出的全部事件，Observability 原始数据 | run_id、seq、type、iteration、parent、data(JSON)、duration_ms |

### V0.3 RAG Engine（迁移 `b4d8f1a6c2e9`）

设计详见 [04-rag.md](04-rag.md)。

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `rag_indexes` | 一份持久化检索索引（BM25 + 向量 + chunk 元信息） | name、embedder、bm25(JSON)、vectors(JSON)、meta(JSON)、chunk_count、build_ms |

不改 `documents.status`：其 `indexed` 是阶段 1 的「LLM 分类完成」，RAG 索引状态以 `rag_indexes.meta` 为准。

### V0.7 Evaluation（迁移 `e5b9c3d8a1f7`）

设计详见 [05-evaluation.md](05-evaluation.md)。

| 表 | 用途 | 关键字段 |
| --- | --- | --- |
| `evaluation_datasets` | 评测数据集全量（含 cases） | dataset_id、kind、data(JSON)、case_count |
| `evaluation_experiments` | 实验结果全量（含 case 级明细） | experiment_id、dataset_id、target_type、config(JSON)、result(JSON)、pass_rate |

## 2. 存储分工

| 存储 | 职责 |
| --- | --- |
| PostgreSQL | 权威来源：业务数据、本体元数据、任务、规则、评测结果 |
| pgvector | 文档 Chunk 的向量检索 |
| PostgreSQL tsvector | BM25 全文检索 |
| Neo4j | 知识实体与关系的图查询投影，通过 Outbox 从 PostgreSQL 同步 |
| Redis | 缓存、会话、任务状态（阶段 4 引入 Worker 时） |

本地开发默认 SQLite，见 [ADR-003](../06-decisions.md)。

## 3. 后续规划

| 阶段 | Schema | 表 |
| --- | --- | --- |
| 3+ | rag | retrieval_profile（检索策略持久化）、retrieval_log（检索日志，Evaluation 用）；chunk embedding 已存于 `rag_indexes.vectors` |
| 3 | graph | entity_mapping、graph_sync_task（Outbox） |
| 4+ | agent | agent（配置）、agent_version、tool（注册表持久化）、skill；V0.5 起 |
| — | memory | `agent_memories`（已实现 V0.5 提前）：memory_id、kind、content、tags、run_id |
| 5 | evaluation | dataset、dataset_item、experiment、evaluation_result |
| — | iam | user、role、permission |

## 4. 设计原则

1. **模型版本不可变**：已发布的本体版本只能新增版本修改。
2. **证据必须可追溯**：每个自动抽取的概念、关系、规则都关联 Evidence。
3. **图谱靠同步机制保持一致**：PostgreSQL 为准，Neo4j 用 Outbox 投影；幂等消费、失败重试、死信、重建索引。
4. **审计字段统一**：created_at、updated_at、created_by、updated_by、version、status。
5. **LangGraph Checkpoint 用官方 Checkpointer**：业务表只存关联 ID 与必要运行状态。