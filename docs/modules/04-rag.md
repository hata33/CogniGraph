# 模块设计 04 · RAG Engine

> V0.3（第 3～4 周）。定位见 [../10-platform-vision.md](../10-platform-vision.md) §5.3。代码：`backend/app/rag/`。
>
> 一句话：**检索算法是纯函数、索引可序列化、模型可插拔——没密钥也能跑完整链路，有密钥自动升级。**

## 1. 设计目标

| 目标 | 落点 | 面试讲点 |
| --- | --- | --- |
| 可测试 | BM25 / RRF / cosine 全是纯函数，不碰 DB | 单测能验证 Okapi 公式到小数点 |
| 可替换 | `Embedder` Protocol；BM25 可换 tsvector，向量可换 pgvector | 索引器与检索器只认接口 |
| 可对照 | 索引按 embedder 名缓存多份；`/compare` 同查询跑三模式 | Evaluation 的 EXP-002 vs EXP-003 |
| 可溯源 | 每个 `Hit` 带 chunk / document / page；`build_context` 生成 `[n]` 引用 | 回答里的 `[1]` 能点回原文 |
| 没密钥也跑 | `HashingEmbedder` 零依赖；有 `DASHSCOPE_API_KEY` 自动切 `APIEmbedder` | CI 和本地开发不依赖外部服务 |

## 2. 结构

```plaintext
app/rag/
  tokenizer.py   CJK bigram + 拉丁小写；BM25 与 Hashing 共用
  bm25.py        Okapi BM25（k1=1.5, b=0.75，Lucene IDF），可序列化
  vector.py      Embedder Protocol · HashingEmbedder · APIEmbedder · VectorIndex（暴力余弦）
  fusion.py      RRF 融合 · Hit · build_context（带编号引用）
  retriever.py   Retriever：多路召回 → 融合 → 可选 reranker；RetrievalTrace
  indexer.py     DB chunk → 索引 → rag_indexes 表；增量 / 删除 / 持久化
  service.py     对外入口；make_rag_tools 注册 search_knowledge / list_knowledge
```

## 3. 关键决策

### 3.1 为什么自写 BM25 而不用 FTS5 / tsvector

- 一个 `Retriever` 要在 SQLite 和 PG 上行为一致，否则对照实验不可信
- 几千 chunk 的纯 Python 足够快（建索引 ~ms 级，检索 ~10ms 级）
- 公式能逐项讲清：`IDF · tf·(k1+1) / (tf + k1·(1-b+b·|d|/avgdl))`
- 换底层存储时只换 `BM25Index` 实现，`Retriever` 不动

### 3.2 为什么 HashingEmbedder 不带符号

标准 feature hashing 用随机符号抵消桶碰撞。但**短 query 对长 doc** 场景下，doc 里大量 query 没有的 token 各带随机符号，累加噪声会压过共享 token 的信号，余弦可能为负（实测 -0.04）。全 +1 时碰撞只会高估不会反相，实测相关 0.34 / 无关 0.10，区分度 3.5 倍。代价是碰撞时相似度虚高，对 baseline 可接受。

### 3.3 分词用 CJK bigram 而非词典

零依赖、确定性、对企业名和指标名等新词友好。"资产负债率" → `资产 产负 负债 债率`，与"负债"共享一个 token，天然有模糊匹配。与 FTS5 trigram、pgvector `zhparser` 之外的方案思路一致。

### 3.4 索引持久化：一张表一份索引

`rag_indexes(name, embedder, bm25 JSON, vectors JSON, meta JSON)`。

- `name` 默认 `default`；`embedder` 记录生成向量用的 embedder
- `load()` 时 `embedder` 不匹配 → 返回 None → 触发重建。配了密钥后第一次请求自动升级为真 embedding
- 不改 `documents.status`：那个字段的 `indexed` 是阶段 1 的「LLM 分类完成」，与 RAG 索引状态正交

### 3.5 RRF 而非分数加权

BM25 分数（无上界）和余弦（[-1,1]）不可比，加权求和要先归一化，而归一化方式会影响结果。RRF 只看排名：`Σ 1/(k + rank)`，`k=60`，对异常分数鲁棒。多查询（Multi-Query）先在同路内 RRF，再跨路按权重 RRF。

## 4. 检索流程

```plaintext
query ──► [query_rewriter?] ──► 多个 q
                                ├── BM25(q) × candidate_k ──► 同路 RRF ─┐
                                └── Vector(q) × candidate_k ─► 同路 RRF ─┴─► 跨路 RRF(weights)
                                                                              │
                                            meta filter (category / doc) ◄──┤
                                                                              ▼
                                                                    [reranker?] → top_k Hit
                                                                              │
                                                          build_context → "[1] (file p.3) …" + citations
```

`RetrievalTrace` 记录：改写后的查询、各路候选数、融合后数量、是否 rerank、最终返回数。Evaluation 用它做错误归因（"没召回"vs"召回但排后面"）。

## 5. API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/rag/index/build` | 全量重建（`force`）或加载已有 |
| GET | `/api/rag/index` | 索引列表 |
| POST | `/api/rag/search` | 检索；`mode` = bm25 / vector / hybrid |
| POST | `/api/rag/compare` | 同查询跑三模式 + 重叠度分析 |

Agent 工具：`search_knowledge(query, top_k, category)` 返回 context + citations；`list_knowledge()`。

## 6. V0.3 范围

**做**：分词、BM25、Hashing / API embedder、向量检索、RRF、三模式检索、元数据过滤、非 LLM reranker（短语加分 + 长度惩罚）、索引持久化与增量、Agent 工具、API。

**不做**（后续）：
- ~~语义 chunking / 父子分块~~ 已实现（2026-12-25）：`chunk_semantic`（相邻句嵌入相似度断开）与 `chunk_parent_child`（child 命中、parent 拼上下文，`Hit.parent_content` / `build_context` 已接入）；上传 API `chunk_strategy` 参数三选
- LLM Query Rewrite / Multi-Query（钩子已留）
- 真 Reranker（BGE cross-encoder）
- GraphRAG（需要图投影，阶段 5）
- HNSW（万级以上再换）

## 7. 面试讲点

1. **BM25 三个参数各管什么**：k1 控制词频饱和（越大越不饱和），b 控制长度归一化强度（0 不管长度，1 完全按平均长度归一），IDF 让稀有词权重高。
2. **为什么 RRF 不是加权求和**：分数尺度不可比，归一化会引入新偏差；排名是序数信息，更鲁棒。
3. **Hybrid 比单路好在哪**：BM25 抓精确词（企业名、指标名、编号），向量抓同义改写（"负债率" vs "资产负债率"）。`/compare` 的 `only_vector_in_hybrid` 就能量化向量的增量贡献。
4. **HashingEmbedder 的定位**：它是 baseline，不是生产方案。价值在于让整条链路（索引 → 检索 → 融合 → 引用 → Agent 工具）在没有外部服务时完整可测，并且给 Evaluation 提供对照基线。