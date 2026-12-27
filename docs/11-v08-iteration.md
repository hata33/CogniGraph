# 11 · V0.8 迭代：LightRAG 深度集成、DeepEval 接入与评估体系完善

> 分支：`feature/lightrag-deepeval-integration`（基准 e1928a1）。本文是本次迭代的技术设计与任务进度文档，随开发持续更新。
> 上位定位见 [10-platform-vision.md](10-platform-vision.md)。架构原则：六大引擎冻结；自研为主、框架为对照；第三方通过 Adapter 接入，不侵入核心。

## 0. 任务清单

| # | 任务 | 优先级 | 状态 |
| --- | --- | --- | --- |
| M1.1 | 统一 Agent Runtime 配置及 Guard（RuntimeFactory） | P0 | DONE（commit 97067f9） |
| M1.2 | 修复 HITL 多工具审批恢复（工具批次持久化） | P0 | DONE（同上） |
| M1.3 | 修复 RAG 重复检索调用 | P0 | DONE（2b8aced） |
| M1.4 | 修复 Windows 兼容性（tiktoken 词表 / MCP 子进程 env / UTF-8） | P0 | DONE（首个提交） |
| 基线 | 依赖修复：nano-vectordb 版本约束 / numpy / python-dotenv | P0 | DONE（76fe79c） |
| M2.2 | 统一检索抽象（RetrieverProtocol + Provider 注册表） | P0 | DONE（8c162cd） |
| M2.3 | LightRAG 生命周期与多索引存储管理 | P0 | DONE（1362612 + 63d10c4） |
| M2.4 | 知识库与 LightRAG 打通（双索引模式 + 后台构建） | P0 | DONE（63d10c4） |
| M2.5 | LightRAG 接入 Agent Runtime 工具 | P0 | DONE（94d9d34） |
| M3.2/3.3 | DeepEval 可选依赖组 + Adapter | P0 | DONE（deepeval 提交） |
| M3.4 | DeepEval 接入 LLM Gateway（自定义 Judge Model） | P0 | DONE |
| M3.5 | 官方指标集成与 Native 映射表 | P0 | DONE（modules/07 §4） |
| M4.1 | Evaluation Target 扩展（lightrag / unified 双 provider） | P0 | DONE |
| M4.2 | 企业投资风险虚构评估数据集（12 文档 + 60 题 + 校验器） | P0 | DONE |
| M4.3 | 实验 A：Native RAG vs LightRAG 对照 | P0 | DONE——native 四方案真实数据；lightrag 无密钥如实 skipped（results/experiment_a.json） |
| M4.4 | 实验 B：自研评估器 vs DeepEval 对照 | P0 | DONE——tool_correctness 54/54 双侧一致；LLM 指标 54/54 双侧 skipped（results/experiment_b.json） |
| M4.5 | 实验 C：Ontology + LightRAG + Agent 协同场景 | P0 | DONE——场景/清单/异常矩阵落盘，需密钥环境执行（results/experiment_c.json） |
| M6 | 前端：RAG Playground / Evaluation Lab / Agent Debugger / Knowledge Hub | P1 | DONE（ae13f1d） |
| M7.1 | 自动化测试补全与全量验证 | P0 | DONE——309 tests / 0 failed / cov 88% / ruff clean / build+lint 过（1d58673） |
| M7.2 | 技术文档（modules/06-09、experiments/01-03、interview） | P1 | DONE |
| — | 最终交付报告 | — | 见本文档 + git log |

## 1. 基线验证记录（2026-12-26，分支创建时）

| 项 | 结果 |
|---|---|
| `uv sync` | **失败**：`nano-vectordb>=1.2` 不存在（PyPI 最高 0.0.4.3），且 uv.lock 缺 LightRAG 全部依赖（e1928a1 提交了 pyproject 但未成功 lock） |
| 修复 | 约束改 `>=0.0.4.3`；补 `numpy`（lightrag_bridge embedding 直接 import）、`python-dotenv`（lightrag.py 顶层 import）；重新 `uv lock`（commit 76fe79c） |
| `uv run pytest` | 261 passed / 1 failed：`test_mcp.py::test_stdio_subprocess_end_to_end`（Windows 子进程 env 剥离 + GBK/UTF-8 解码，见 §2.4） |
| `uv run ruff check` | 通过 |
| `alembic upgrade head` | 通过（head = c9e4b1d6a8f3 评估数据集版本谱系） |
| `pnpm build` / `pnpm lint` | 通过 / 7 warnings 0 errors |

## 2. M1 已知问题根因分析（代码审计结论）

### 2.1 Runtime 配置与 Guard 不统一

四处各自构建 Runtime/Guard，语义互相矛盾：

| 构建点 | Guard 来源 | 问题 |
|---|---|---|
| `POST /api/agent/run`（routes/agent.py `_runtime(db, req)`） | 从 RunRequest 构建 | 基本正确；但 `RunConfig(**req.model_dump())` 把用户 prompt 灌进 `cfg.task`（Gateway 路由任务名）→ 路由退回默认模型 |
| `POST /api/agent/stream` | `_runtime(db, None)` → **默认值**（10 迭代 / 50k token / 无 allowlist） | cfg 拿到用户参数但 Guard 用默认值 → **token_budget/allowlist/idempotency 全不生效**（报告的 budget_exceeded vs completed 不一致根因） |
| `POST /runs/{id}/resume` | `_runtime(db)` → 默认值 | 同上；且 `_config_from_run` 只恢复 5 个字段，temperature/task/tags/auto/idempotency/ontology_version_id 丢失 |
| `evaluation/targets.py AgentTarget` | 硬编码默认 | `tool_allowlist` 只进 RunConfig（展示过滤），**GuardChain 没有 ToolAllowlistGuard**（执行权限不生效） |

空白名单语义错误：`if req.tool_allowlist:`——空集为 falsy → 空白名单被当成"全部允许"。展示（`_tool_names`/`ToolSelection`）与执行（Guard）两处都错。

### 2.2 HITL 多工具审批丢批

`_loop` 遇到需审批工具时 `state.pending_approval = {"tool_call": call}` 后直接 return——同轮 assistant.tool_calls 的**其余工具全部丢失**。恢复后每个 tool_call 没有对应 tool message，违反 OpenAI 消息配对约束。审批记录也不含批次信息，无法支持"同批多工具依次审批"。

### 2.3 RAG 重复检索

`retriever.py search()`：候选召回阶段后，为生成 `rank_scores`（121-126 行）对每个 query **无条件再跑一遍** BM25+Vector——不看 mode。实测单查询调用次数 bm25 模式=2/1、vector=1/2、hybrid=2/2，Embedding 请求随之翻倍。

### 2.4 Windows 兼容

1. `data/tiktoken/*` 被 `core.autocrlf=true` 转成 CRLF（`git ls-files --eol`：i/lf w/crlf），BPE 缓存按字节解析，换行破坏词表；
2. `test_mcp.py` 子进程 env 硬编码 Unix 极简环境（缺 SystemRoot → Python 初始化失败；`text=True` 用 GBK 解码 UTF-8 输出 → UnicodeDecodeError）。

## 3. M1 修复设计

### 3.1 RuntimeFactory（`app/agent/factory.py`）

单一事实来源：**RunConfig 驱动一切**。

```plaintext
RunRequest / StreamRunRequest / AgentTarget.config / resume(持久化 config)
        │  统一解析（normalize）
        ▼
   RunConfig（含 ontology_version_id）
        ├─► build_guard_chain(cfg)      执行权限：MaxIterations / TokenBudget / Allowlist(≠None 即启用，空集=全禁) / Idempotency
        ├─► build_runtime(db, cfg)      registry 按 ontology_version_id 重建
        └─► persist / restore           config 全字段序列化，resume 完整还原
```

- 展示过滤（ToolSelection：模型看到哪些工具 schema）与执行权限（ToolAllowlistGuard：哪些工具真的能跑）同源于 cfg，但 Guard 是执行的唯一权威；
- `tool_allowlist=None` → 全部；`set()` 空集 → 全禁（schema 不展示 + Guard 全拦截）；
- resume 用 DB 乐观锁抢占（`UPDATE agent_runs SET status='running' WHERE run_id=? AND status='waiting_human'`），输者 409，防并发双恢复。

### 3.2 工具批次（state 扩展）

```json
AgentState += {
  "tool_batch": [call, ...],   // 本轮 assistant 全部 tool_calls（审批暂停时持久化）
  "tool_batch_cursor": 1        // 批内游标：下一个待处理的下标
}
```

- `_process_batch()` 统一处理一轮 tool_calls：guard → 审批暂停（游标推进到待审批项）/ 执行 / 软拦截 / 幂等缓存；
- resume：先解决 pending 项（批准执行/拒绝 error），再从 `cursor` 续跑剩余工具——每个 tool_call_id 都有 tool 消息；
- 同批多个审批工具 → 依次暂停/恢复（每次恢复重建审批现场）；
- 审批执行的副作用工具以 `canonical_key(name, args)` 为稳定幂等键记入 `state.executed`（人工确认过意图，run 内防重复执行；不宣称 exactly-once，进程崩溃于"已执行未落盘"窗口时语义为 at-least-once，文档明示）。

### 3.3 检索复用首次召回分数

首次召回时顺带收集各路原始分（同 candidate_k、同 query，数据完全一致），`rank_scores` 直接复用；未启用通道零调用。验收：bm25=1/0、vector=0/1、hybrid=1/1。

### 3.4 Windows

1. 根 `.gitattributes`：`backend/data/tiktoken/** -text`（字节级保护），工作区重检出恢复 LF；
2. `test_mcp.py`：`env = os.environ | {CG_DATABASE_URL, PYTHONIOENCODING=utf-8}`，`subprocess.run(..., encoding="utf-8")`。

## 4. M2 统一检索抽象设计

既有 `Retriever`（native）与 `lightrag_bridge`（图谱）两套入口，Playground/评估各自拼参数。抽象原则：**只做协议层，不动算法**——BM25/Vector/RRF 纯函数原样保留，LightRAG 走 Provider 适配。

```plaintext
RetrievalRequest(query, provider, mode, top_k, candidate_k, index_name,
                 filters, rerank, rewrite, only_context, trace_enabled)
        │
RetrieverRegistry ──► RetrieverProtocol.retrieve(req) -> RetrievalResult
        ├── NativeRetriever   → app/rag/retriever.py（BM25/Vector/Hybrid + RRF + rerank）
        └── LightRAGRetriever → app/rag/lightrag_bridge（naive/local/global/hybrid/mix）
                ▼
RetrievalResult(hits[], context, answer?, sources[], entities?, relations?,
                scores?, latency_ms, token_usage, trace, warnings[])
```

- 字段诚实原则：LightRAG 不回填的字段为空/`unavailable`，不伪造 chunk_id/分数/引用；
- Native Hit 的 chunk_id 可靠映射原始文档；LightRAG 只回填 sources（file_path 引用），实体/关系来自其查询响应；
- /api/rag/unified/search + /compare 统一入口，Playground 与 Evaluation Target 都走这一层。

## 5. M2 LightRAG 生命周期与知识库打通

- `app/rag/graph_index.py`：实例注册表（asyncio.Lock 并发初始化保护）、索引状态表 `graph_indexes`（status: pending/building/ready/failed + doc_counts + embedding 维度/模型 + 错误信息 + 构建耗时）、文档映射表 `graph_index_documents`（document_id ↔ lightrag doc id，幂等写入）；
- 上传管线可选 `index_mode`: native / lightrag / dual；图谱构建走 FastAPI BackgroundTasks（项目规模内足够，Celery 引入时接口不变）；
- 生命周期：FastAPI shutdown 释放实例（finalize_storages）；index_name 白名单字符校验防路径越界；embedding 模型/维度变更 → 需重建标记；
- 本地存储（JsonKV/NanoVectorDB/NetworkX 文件）限制：单进程部署，多实例需共享盘或换 PG 存储——文档明示。

## 6. M2 Agent 图谱工具

`search_knowledge`（native）已有；新增 `search_graph`（LightRAG 检索，返回 context + entities + relations + sources，Token 预算内截断）、`list_graph_indexes`。工具失败/无密钥返回结构化 error，Agent 可降级换 search_knowledge。

## 7. M3 DeepEval 集成设计

- 可选依赖组 `[project.optional-dependencies] deepeval`，基础服务零感知（import 失败 → provider 注册表不含 deepeval）；
- `app/evaluation/providers/`：base.py（EvaluationProvider 协议）/ native.py（包装现有 evaluators）/ deepeval_adapter.py（官方 Metric + TestCase）/ deepeval_model.py（自定义 Judge Model → LLM Gateway）/ registry.py；
- 判分语义：passed/failed/skipped/error 四态，无密钥=skipped 不冒充通过；
- Native↔DeepEval 指标映射表见 docs/modules/07-deepeval-integration.md。

## 8. M4 实验设计

数据集 `backend/examples/enterprise_risk/`：12 份虚构业务文档（企业投资、财务风险、股权、担保、制度）+ 60 条评估问题（6 类×10：直接事实/同义改写/多跳关系/跨文档综合/数值规则/无答案冲突），JSONL + 导入脚本 + 校验脚本，答案与文档内容严格一致、标注 auto-generated。

实验 A/B/C 通过 `experiments/` 脚本可复现执行；无密钥环境下 LLM 相关指标记录为 skipped/blocked，不填虚构数值。

## 9. 进度日志

- 2026-12-26：分支创建；基线验证（§1）；依赖修复 76fe79c；M1 根因分析（§2）；`.gitattributes` + MCP 测试修复；RuntimeFactory + 工具批次 + 检索去重实现与测试。
- 2026-12-27：统一检索抽象（provider 协议 + registry + unified API）；graph_index 生命周期管理 + 双索引管线；Agent search_graph 工具；DeepEval 可选依赖 + provider 适配 + Gateway Judge Model；评估 Target 扩展（lightrag/双 provider）；企业风险数据集 + 导入/校验脚本；实验 A/B/C 运行器与结果记录；前端四页完善；文档与面试资料。
