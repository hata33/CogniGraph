# 模块设计 08 · 统一检索协议

> V0.8。代码：`backend/app/rag/unified.py`。
>
> 一句话：**只做协议层，不动算法——Native 与 LightRAG 走同一请求/结果结构，字段诚实原则贯穿：不可比的量纲显式声明，缺失的字段留空不伪造。**

## 1. 解决什么问题

统一前有两条并行入口：自研 `svc.search`（RagPlayground 用）与 `lightrag_bridge.query`（图谱路由用），参数拼法、返回结构、能力字段完全不同——"BM25 和 local 模式哪个召回好"这类问题没有统一的提问方式，评估 Target 也要为两个引擎写两套适配。统一协议之后：一个请求结构、一个结果结构、一处可比性声明。

## 2. 结构

```plaintext
RetrievalRequest  query / provider(native|lightrag) / mode / top_k / candidate_k
                  index_name / filters(category, document_id) / rerank / rewrite
                  only_context / trace_enabled
        │
RetrieverRegistry ── RetrieverProtocol.retrieve(req)
        ├── NativeRetriever    → app/rag/service.search（BM25/Vector/RRF/rerank 原样）
        └── LightRAGRetriever  → bridge.query_data（aquery_data 结构化检索）
        │
RetrievalResult   provider / mode / hits[UnifiedHit] / context / answer?
                  sources / entities? / relations? / scores?
                  latency_ms / token_usage? / trace / warnings
```

UnifiedHit：native 回填可靠 `chunk_id`/`document_id`/`rank_scores`；LightRAG 只有 `content`/`source`/`reference_id`——它没有 native chunk 的概念，**空就是空**。

## 3. 可比范围声明（协议核心）

| 维度 | native | lightrag | 可比？ |
| --- | --- | --- | --- |
| 命中内容（文本片段） | ✅ | ✅ | **可比**（实验 A 的证据命中对照基于此） |
| 来源（文件/引用） | ✅ | ✅（file_path/reference_id） | 可比 |
| 延迟 | ✅ | ✅ | 可比（注意 LightRAG 关键词抽取含 LLM 调用） |
| 分数 | RRF 融合分 | 内部权重 | **不可比**（量纲不同，协议注释与实验结果双处声明） |
| chunk_id / rank_scores | ✅ | ❌（None） | 不可比 |
| 实体/关系 | ❌ | ✅ | native 侧无图 |
| answer（生成） | ❌（answer=None） | ✅ | 只有完整问答实验可比 |

## 4. 入口

| 调用方 | 用法 |
| --- | --- |
| API | `POST /api/rag/unified/search`（单方案）、`/unified/compare`（八方案并排 + native 重叠度） |
| Evaluation Target | `UnifiedRetrievalTarget`（provider 可配——实验 A 同一 Target 语义跑两个引擎） |
| RAG Playground | 引擎切换 + 八方案对照页 |
| Agent 工具 | search_graph 内部走 bridge（不经协议层——工具需要更细的预算控制） |

## 5. 测试

`tests/test_lightrag_integration.py` 统一协议部分：
- native provider 命中带可靠 chunk_id、answer=None（不伪造生成能力）
- registry 未知 provider 报可用列表；provider 名受正则约束
- LightRAG 空索引诚实空（entities/relations None 或空）、失败进 warnings 不伪造
- filters 对 lightrag 无效 → warnings 明确提示"1.5.9 查询不支持元数据过滤"
- compare_across 八方案结构一致（native hits 有 chunk_id，lightrag 无——协议一致性断言）

## 6. 局限

- `filters` 只映射 native 的 category/document_id；LightRAG 侧告警忽略（1.5.9 无查询期元数据过滤）
- `candidate_k` 只对 native 生效（LightRAG 的 chunk_top_k 未透传）
- token_usage 仅在真实计量可得时回填（当前两侧都不聚合，None）

## 7. 面试讲点

1. **协议设计的减法**：没有引入新抽象层去"统一"两边的分数量纲——统一的是输入输出形状，量纲差异被显式声明而不是抹平。面试常见追问："为什么不把分数归一化？"答：归一化引入的偏差比差异本身更难解释。
2. **Provider 模式的边界**：第三方框架细节（LightRAG 的信封结构、JSON 契约）全部封在 Provider 内部，协议层不感知——这正是"第三方不侵入核心"的具体形态。
