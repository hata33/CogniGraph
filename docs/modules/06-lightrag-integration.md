# 模块设计 06 · LightRAG 集成（GraphRAG 对照）

> V0.8。定位见 [../10-platform-vision.md](../10-platform-vision.md) §5.3 GraphRAG。代码：`backend/app/rag/lightrag_bridge.py`、`backend/app/rag/graph_index.py`、vendored `backend/vendor/lightrag/`（HKUDS/LightRAG @ 1.5.9，未改动）。
>
> 一句话：**LightRAG 是检索的对照方案而不是替代——自研 BM25/Vector/RRF 原样保留，GraphRAG 通过 Provider 适配接入，所有集成决策围绕"诚实"展开：失败如实抛、缺失如实空、状态如实记。**

## 1. 解决什么问题

自研 RAG 擅长精确词匹配（BM25）与语义近邻（向量），但多跳关系问题（"A 为 B 担保、B 又为 C 担保，A 和 C 什么关系？"）需要实体级检索——文档级 chunk 天然把关系切散。GraphRAG 在抽取阶段把实体和关系显式建图，检索时沿图扩展。我们要验证：在这类问题上 LightRAG 是否值得引入、代价是什么（构建 LLM 成本、查询 LLM 成本、维护复杂度）。

## 2. 为什么这样设计

| 决策 | 理由 | 替代方案 |
| --- | --- | --- |
| vendor 源码集成（非 pip 安装） | 需要读源码核对 1.5.9 的真实行为（信封结构、吞错语义、命名空间注册表都是读源码发现的）；面试讲点 | pip 依赖（升级不可控，无法核对行为） |
| LLM/Embedding 走 Gateway 适配 | 与自研 RAG 同一模型路由、成本统计与降级链 | 独立配置 OpenAI key（违反"复用 Gateway"原则） |
| 专用事件循环线程（_LoopRunner） | LightRAG 全异步管道；同步调用方（Agent 工具/评估 Target）与 FastAPI 都收敛单循环，避免跨循环重复 initialize_storages | 每次新建循环（初始化翻倍）或 asyncio.run（嵌套循环炸） |
| 状态表 + 文档映射表 | 上传异步构建、失败重试、代数重建都需要状态机；Document ↔ LightRAG doc id 的映射保证幂等 | 直接 ainsert 不记状态（失败静默、无法重试） |

## 3. 架构

```mermaid
flowchart TB
    subgraph 上传管线
        U[POST /api/documents<br/>index_mode=native/lightrag/dual] --> P[ingest 解析切分]
        P --> A[attach_documents 登记映射]
        A -. BackgroundTasks .-> B[build_graph_index]
    end
    subgraph graph_index.py 生命周期
        B --> S1[pending→building→ready/failed]
        S1 --> D[(graph_indexes<br/>generation/embedder/维度/耗时)]
        A --> M[(graph_index_documents<br/>doc-doc 映射/幂等键)]
    end
    subgraph lightrag_bridge.py 桥接
        B --> R[get_lightrag 实例缓存<br/>index_name 白名单校验]
        R --> LR[LightRAG 1.5.9<br/>切片→抽取→三路索引]
        LR --> ST[(JsonKV/NanoVectorDB/NetworkX<br/>本地文件存储)]
        Q[query_data aquery_data] --> U2[unified.py LightRAGRetriever]
        SG[Agent search_graph 工具] --> Q
    end
    GW[LLM Gateway] -.-> LR
    HE[HashingEmbedder/APIEmbedder] -.-> LR
```

## 4. 集成中发现的真实坑（源码考古记录）

这些全部是读 1.5.9 源码 + 真实管道测试发现的，也是 vendor 集成的价值证明：

1. **`ainsert` 吞错**：LLM 抽取失败只记日志，调用不抛——doc_status 表才是真相。桥接层写入后必须回查 `doc_status.get_by_id`，failed 时主动抛 RuntimeError（`lightrag_bridge.ingest`）。
2. **信封结构**：`aquery_data` 返回 `{"status","message","data":{…},"metadata"}`，载荷在 `data` 里——按扁平结构取值会得到全空结果且无任何报错。
3. **关键词抽取要 LLM**：local/global/hybrid/mix 查询模式先调 LLM 提取关键词（naive 不需要）——"无密钥只影响生成"的直觉是错的，纯检索也要密钥。
4. **进程级存储命名空间**：实例销毁只从缓存摘除会把命名空间留在 LIVE 注册表，之后**任何新 working_dir** 的实例初始化都 `SharedNamespaceBackingConflictError`——`drop_instance` 必须 finalize 后再摘。
5. **重复插入不重处理**：已存在 doc 的再次 ainsert 只记 duplicate 并创建 `dup-` 影子记录，原 doc 状态不变——失败重试必须先 `adelete_by_doc_id`（连带清 LLM 缓存）再重建。
6. **关键词抽取要 JSON**：`{"high_level_keywords":[], "low_level_keywords":[]}`，非 JSON 输出会被丢弃并静默返回空检索。

## 5. 生命周期语义

| 场景 | 行为 |
| --- | --- |
| 构建中崩溃 | 重试从 pending/failed 文档继续；failed 文档先 delete 再重建（at-least-once，不宣称 exactly-once） |
| embedding 变更 | `mark_embedding_mismatch` 检测维度变化 → error 标记需重建；generation +1 隔离旧代数据 |
| 并发恢复 | build_graph_index 串行处理文档；同一 index_name 的重复 build 请求直接返回 building 状态 |
| 进程退出 | FastAPI lifespan → close_sync：逐实例 finalize + 停 runner 循环 |
| 多进程部署 | 明确限制：本地文件存储单进程独占；多实例需 PG 存储后端（未做，见局限） |

## 6. Agent 集成

- `search_graph(query, top_k, mode, budget_tokens)`：结构化返回 chunks/entities/relations/sources；按 `estimate_tokens` 累积截断，超预算部分在 `truncated` 如实报告；失败返回结构化 error（Agent 可降级 `search_knowledge`）。
- `list_graph_indexes()`：Agent 可感知图谱构建状态。
- Context Engine 侧无侵入：search_graph 输出作为 tool message 自然进入历史压缩流程。

## 7. 测试与验证

`tests/test_lightrag_integration.py`：脚本化 LLM 按官方 prompt 契约响应（tuple-delimiter 抽取记录 + 关键词 JSON），HashingEmbedder 免密钥——跑的是 **vendored 1.5.9 的完整真实管道**（不是 mock）：

- ingest→建图→local 检索命中实体关系（晨曦控股→晨曦新能源 控股关系）
- 多索引目录隔离、index_name 路径越界拒绝
- 空索引诚实空结果；无密钥原样抛 NoModelAvailable
- 失败→doc_status=failed→ingest 抛错→重试 delete+重建成功
- 生命周期：幂等 attach、维度变更检测、force 重建 generation+1
- Agent 工具端到端（含预算截断）

## 8. 局限与后续

- 本地文件存储 → 多进程/多副本需换 PG 后端（LightRAG 官方支持，工作量在配置与迁移）
- 图谱可视化（前端节点图）未做——当前以实体/关系表格呈现
- 增量更新只有整文档级（adelete + 重建），无 chunk 级增量
- 实体数量统计 API 未暴露（Knowledge Hub 显示 doc_count，实体数需查 entities_vdb）

## 9. 面试讲点

1. **为什么 vendor 而不 pip**：三个"读源码才能发现"的行为（吞错/信封/命名空间）决定了集成质量；pip 版本升级会静默改变这些行为。
2. **at-least-once 语义怎么落**：不宣称 exactly-once——诚实标注崩溃窗口；重试用 delete+重建保证收敛到正确状态。
3. **异步桥接**：LightRAG 全 async + 同步调用方共存的单循环收敛方案，比"到处 asyncio.run"好在哪。
4. **成本账**：构建 = chunk 数 × 抽取调用（+gleaning），查询 local/global/hybrid/mix 每次都有关键词抽取 LLM 调用——这是 GraphRAG 的隐性查询税，实验 A 的延迟数据能佐证。
