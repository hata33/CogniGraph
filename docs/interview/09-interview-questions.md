# 面试准备 09 · 面试题集（52 题 · 与实际代码对齐）

> 每题四层：基础回答 → 深入回答 → 项目实际实现（源码路径）→ 追问与不足。
> 所有源码路径都在 `backend/` 下。引用的行为都经测试锁定（无"应该"）。

## A. Agent Runtime（10 题）

### A1. 为什么自己实现 Agent Runtime 而不用 LangGraph？

**基础**：需要完全掌控执行循环的每个决策点（迭代、预算、审批），事件驱动的可观测设计要求 Runtime 是唯一副作用源。

**深入**：LangGraph 的 StateGraph/Checkpointer/interrupt 概念都对，但封装后看不见三件事：① 每轮模型调用前的上下文如何组装；② 工具批次执行时消息配对不变量谁维护；③ 审批暂停后状态怎么从 JSON 完整恢复。自己写（约 1000 行）后这些全是自己的代码，再对照 LangGraph 能讲清两者的取舍。

**实现**：`app/agent/runtime.py`（_loop/_process_batch）、`app/agent/factory.py`（统一构建）、ADR-007/008。

**追问**：自研 Runtime 的最大短板？——生态：没有 LangGraph 的 interrupt 节点图、没有现成的 subgraph 模式库；Multi-Agent（`multi_agent.py` spawn_subtask）是最小实现，复杂拓扑就得自己搭。

### A2. 你的 Agent 状态机长什么样？

**基础**：running ⇄ waiting_human → completed / failed / max_iterations / budget_exceeded / blocked。

**深入**：两个非直觉设计：① max_iterations/budget_exceeded 是**终态**（Guard 硬拦截）不是异常；② waiting_human 不是终态——它是循环的暂停点，恢复后回到 running（ADR-008：暂停+Checkpoint+返回，不阻塞等待）。

**实现**：`app/agent/state.py`（TERMINAL_STATUSES）、`runtime.py` resume()。

**追问**：为什么 blocked 和 budget_exceeded 分开？——归因需要：blocked 通常是配置问题（白名单全禁），budget_exceeded 是资源耗尽，修复动作完全不同（attribution.py 消费这个区别）。

### A3. 多工具调用批次怎么保证消息配对完整？

**基础**：一轮 assistant.tool_calls 的每个 id 都必须有对应 tool 消息，否则下一轮模型调用会被 API 拒绝。

**深入**：难点在 HITL——审批暂停可能发生在批次中间。V0.8 修复（M1.2）：整批持久化（`state.tool_batch` + `tool_batch_cursor`），暂停时游标指向待审批项；resume 处理完该项后从 cursor+1 续跑剩余工具。不变量：**每个 tool_call_id 最终都有 tool 消息**，拒绝的用 error 内容作为 tool 消息喂回。

**实现**：`runtime.py _process_batch()`；测试 `test_agent_runtime.py::test_batch_*`（含序列化往返的进程重启恢复）。

**追问**：崩溃在"工具已执行、checkpoint 未落盘"窗口？——at-least-once：恢复后可能重复执行。副作用工具靠审批时写入的幂等键（canonical_key）在 run 内防重；跨 run 的 exactly-once 需要外部事务，不宣称。

### A4. Checkpoint 和日志的区别？

**基础**：日志给人看，Checkpoint 是可执行状态——resume() 直接 load() 后继续循环。

**深入**：Checkpoint 表按 (run_id, iteration) 保留全部历史不覆盖——"第 3 轮时模型看到了什么"可回放（Context Inspector 的数据源）。V0.8 后 config 也是恢复的一部分：AgentRun.config 存 RunConfig 全字段快照（to_persist/from_persist），resume 时据此重建 Guard 链与 registry（含 ontology_version_id）。

**实现**：`checkpoint.py`（DBCheckpointStore）、`runtime.py` RunConfig._PERSIST_FIELDS。

**追问**：为什么 resume 不复用请求参数？——API 层确实从 AgentRun.config 还原（`routes/agent.py resume`）；Runtime 层的 config 参数是测试与程序化恢复的直通道。两条路最终同一份数据。

### A5. Execution Guard 有哪几种？软硬拦截怎么分？

**基础**：MaxIterations / TokenBudget（硬：终止 run）；ToolAllowlist（软：error 喂回模型自纠）；Idempotency（命中返回缓存）。

**深入**："工具错误是结果，Guard 硬拦截才终止"（ADR-009）——模型调工具失败是常态，一失败就终止会非常脆弱。V0.8 修复的语义细节：`tool_allowlist=None`=全部、`set()`=全禁（此前空集被 falsy 判断当成全部）；展示筛选（ToolSelection：模型看到什么 schema）与执行权限（ToolAllowlistGuard：什么真的能跑）同源但独立生效。

**实现**：`guards.py`、`factory.py build_guard_chain`（RunConfig 驱动，四处构建点统一）、`runtime.py _process_batch`。

**追问**：怎么证明 /run 和 /stream 行为一致？——契约测试（`test_agent_api.py::test_run_and_stream_contract_*` 三组：budget_exceeded / allowlist 空集 / max_iterations）。

### A6. HITL 为什么用"暂停+返回"而不是"阻塞等待"？

**基础**：HTTP 请求不该挂几分钟等人；进程重启不能丢状态；多实例部署任意节点可 resume。

**深入**：V0.8 补了并发恢复保护：`UPDATE agent_runs SET status='running' WHERE run_id=? AND status='waiting_human'` 条件更新抢占，两个并发 resume 只有一个成功（409）。多实例部署时这是正确性保证不是优化。

**实现**：`runtime.py resume() _claim_run`。

**追问**：没有 DB 的场景？——InMemoryCheckpointStore 用于测试，此时抢占退化为 True（单进程无并发）。

### A7. 事件模型为什么是"唯一副作用"？

**基础**：Runtime 不写 Trace 表、不推 SSE，只调 sink.on_event()——观测能力=加 sink，不改 Runtime。

**深入**：Event 带 run_id/seq/iteration/parent 构成树；InMemorySink（测试）/DBEventSink（落库）/QueueSink（SSE）/CompositeSink（扇出，单 sink 异常不影响主流程）。Evaluation 从 agent_events 取轨迹，与 Runtime 零耦合（ADR-007）。

**实现**：`events.py`；resume 用 `_last_seq` 续接 seq 保证跨暂停单调。

### A8. SSE 流式执行要注意什么？

**基础**：事件逐条推送（run_started → … → run_final），最后补终态。

**深入**：三个工程点：① 执行在独立线程 + 独立 Session（SQLAlchemy Session 非线程安全，请求作用域 Session 断开后会被关闭）；② /stream 与 /run 同契约——V0.8 之前 /stream 用默认 Guard 跑用户参数（token_budget 完全不生效，budget_exceeded 变 completed 的 bug 根因）；③ SSE 事件流是执行事件不是 LLM token 流——文本 token 流是另一回事（当前未做，区分清楚）。

**实现**：`routes/agent.py stream_run`、`test_agent_api.py::test_run_and_stream_contract_budget_exceeded`。

### A9. 幂等怎么设计的？

**基础**：canonical_key(tool, canonical args) 作为缓存键，run 内同参调用命中缓存不重复执行。

**深入**：只对 idempotent=True 的工具生效（纯查询）；V0.8 扩展：人工审批过的副作用工具也入缓存（`approved=True` 时记录）——人确认过意图，run 内不得重复执行。key 与参数顺序无关（canonical json）。

**实现**：`tools.py canonical_key`、`runtime.py _execute_tool`；测试含"模型重复发起同一付款只执行一次"。

### A10. Runtime 配置的"单一事实来源"怎么落的？

**基础**：V0.8 之前四处构建 Runtime/Guard 各拼各的（SSE 用默认值、resume 丢参数、评估目标 allowlist 只影响展示）——修复为 factory.py 统一：RunConfig 驱动 Guard、registry、展示筛选，同参数必同行为。

**实现**：`factory.py`（build_guard_chain / build_runtime / request_to_config）、RunConfig.to_persist/from_persist 全字段持久化。

**追问**：怎么防止回归？——契约测试三组 + config 持久化断言（config.task 必须是 "agent" 路由名而不是用户 prompt——顺手修掉的隐藏 bug）。

## B. Context Engineering（5 题）

### B11. Token Budget 怎么分？

`context.py TokenBudget`：总预算按 15/25/60 分给 system/tools/history；tools 有硬上限（schema 刚性开销只能筛不能压）。区分单次调用预算（context_budget）与累计预算（token_budget=Guard）——两个概念名字像但完全不同。

### B12. 历史压缩三级怎么防消息配对破坏？

保留最近 keep_recent 条 → 中间 tool 结果截断 → 更早合并为 system 摘要。压缩边界**永远切在完整轮次**（assistant(tool_calls) + 其全部 tool 结果），否则 API 报错——配对安全是压缩算法的第一约束（`context.py _compress_history`）。

### B13. 工具怎么筛选？三种策略的取舍。

all（小注册表）/ allowlist（确定性、审计友好）/ tags（语义分组）/ auto（Tool Retrieval：BM25 按任务文本对工具描述排序取 top N——工具多时的动态发现）。auto 的成本是每次调用重建索引，注册表千级以下不划算（`context.py _select_tools`）。

### B14. Context Inspector 回答什么问题？

"这次模型调用到底看到了什么"——sections 记录每段的 kept/filtered/compacted/dropped 与原因，context_assembled 事件 + state.context_snapshots 落 checkpoint，GET /context/{n} 按轮回放。调试幻觉时第一件事是看它。

### B15. 检索证据怎么进上下文？

两条路：evidence_provider 预取（run 开始按任务检索 top3 进 system Evidence 段，`runtime.py run()`）；模型自主调 search_knowledge/search_graph（tool message 自然进入历史，受历史压缩管理）。预取适合"任务即查询"场景，工具路适合多步探索。

## C. RAG 与 GraphRAG（10 题）

### C16. BM25 三个参数各管什么？

k1 词频饱和（越大越不饱和）、b 长度归一化强度、IDF（Lucene 变体恒正）。为什么自己写：同一 Retriever 要在 SQLite/PG 行为一致，否则对照实验不可信；几千 chunk 纯 Python 10ms 级（ADR-010；实测 p50=2ms，实验 A 数据佐证）。

### C17. 为什么 RRF 不用分数加权？

BM25 无上界、余弦 [-1,1]，加权要先归一化，归一化方式引入新偏差。RRF 只看排名 1/(k+rank)，k=60，对异常分数鲁棒。多查询先同路内 RRF 再跨路按权重 RRF（`fusion.py`）。

### C18. Hybrid 什么时候赢？

BM25 抓精确词（企业名/指标名/编号）、向量抓同义改写。实验 A（Hashing baseline）hybrid≈bm25——嵌入区分度不足时向量路贡献弱；真 embedding 下 /compare 的 only_vector_in_hybrid 量化向量增量。**诚实结论：当前数据不能证明 hybrid 优势，只能证明"没坏"。**

### C19. 检索重复调用的 bug 怎么修的？

`retriever.py` 候选召回后为生成 rank_scores 解释信息又把 BM25+Vector 各跑一遍（不看 mode）——实测通道调用 2/1、1/2、2/2。修复：首次召回时同次收集原始分复用，未启用通道零调用。TDD：先写调用次数断言测试（红）再修（绿），验收 1/0、0/1、1/1。教训：**"诊断信息"不该有独立的 I/O 路径**。

### C20. GraphRAG 解决什么 BM25/向量解决不了的问题？

多跳关系。文档级 chunk 把"A 为 B 担保、B 为 C 担保"切散在两份文档，任何 chunk 相似度都回答不了"A 和 C 什么关系"。LightRAG 抽取阶段显式建实体图，local 模式沿实体邻域检索。验证场景：担保链（experiment C 场景、hop-002/003 问题）。

### C21. LightRAG 集成踩过的最大的坑？

四个全部读 1.5.9 源码发现（vendored 的价值）：① ainsert 吞 LLM 错误（doc_status 才是真相，桥接层回查抛错）；② aquery_data 信封结构（data 里才是载荷，扁平取值全空无报错）；③ 进程级存储命名空间（drop 实例不 finalize 会让任何新 working_dir 初始化冲突）；④ 重复插入不重处理（重试必须先 adelete）。详见 `modules/06` §4。

### C22. 索引生命周期怎么管理？

graph_indexes 表：pending→building→ready/failed 状态机、generation 代数（重建+1）、embedder/维度快照（变更检测→需重建标记）、构建耗时；graph_index_documents：Document↔LightRAG doc 映射（稳定幂等键 doc-{id}）。失败重试：先 delete 再重建（坑④）；失败后 drop 实例让重试用新 Gateway。上传走 BackgroundTasks 不同步阻塞（`graph_index.py`）。

### C23. 统一检索协议为什么不统一分数量纲？

统一的是输入输出形状，不是语义。native RRF 分与 LightRAG 内部权重归一化后比较会引入新偏差且失去可解释性——协议里显式声明"内容可比、分数不可比"（unified.py 注释 + 实验结果 JSON 双处声明）。字段诚实：LightRAG 的 chunk_id/rank_scores 是 None 不是 0。

### C24. search_graph 工具的 Token 预算怎么控？

预算按 estimate_tokens 累积填充（chunks→entities→relations 顺序），超预算丢弃并如实报告 truncated 计数——Agent 知道"我看的是残缺图谱"。工具失败返回结构化 error 而非抛异常（Runtime 的工具错误是结果哲学），Agent 可降级 search_knowledge（`rag/service.py make_graph_tools`）。

### C25. Query Rewrite / Rerank 的现状？

钩子早留好：query_rewriter（LLM 多查询，无密钥自动单查询）与 reranker（确定性短语加分+长度惩罚；"api" 模式接口重排）。实验 A 显示确定性 rerank 在表格类文档上降分（0.2 < 0.25）——已知局限，改进方向是文档类型感知的惩罚开关。

## D. Ontology 与规则（5 题）

### D26. 本体和知识图谱的区别？（LightRAG 语境追问高频）

本体=业务语义契约（Concept/Relation/Rule/Capability，版本治理，人审核后发布）；图谱=从非结构化文本自动抽取的事实候选（实体/关系，无审核语义）。协作：本体提供规则约束（"负债率>75% 是什么意思"），LightRAG 提供事实候选与证据；**禁止 LLM 抽取结果自动覆盖已发布本体**——draft→人工审核→publish 状态机是这道闸门（ADR-005）。

### D27. 规则引擎为什么是纯函数？

风险判断必须可复现可审计——"当时按哪版规则、哪些数据判的"。条件树 {attr,op,value}/{all,any,not} 递归评估，零依赖；数据缺失 ≠ 未触发：missing_attrs 显式报告缺失字段（ADR-006）。LLM 判断"资产负债率是否超标"不可复现也不可解释，所以规则引擎不碰 LLM。

### D28. 三类知识为什么分表？

事实（Instance，看数据源）、关系（Relation，看文档证据 + confidence）、规则（Rule，看版本与适用范围）——可信度与验证方式不同，混在一起无法回答"这个结论依据是什么"。InstanceRelation.kind 区分 observed（文档观察到）/ hypothesis（传导假设）/ derived（计算得出）。

### D29. 版本为什么不可变？

published 只读，修改走新版本（parent_version_id 派生 + Diff）——规则命中记录要能回答"当时按哪版规则判的"（证据审核 review_status 的基础）。发布前强制结构校验，失败拒绝 publish。

### D30. Capability 和 Tool 的区别？

Tool 是原子操作（查数据、算数）；Capability 是带业务语义的流程（偿债风险分析），steps DSL 编排 builtin.*/tool.*/capability.*/llm.*——llm.* 显式标出哪些步骤是模型生成的（审计需要）。执行器在 Agent 层实现为 Skill。

## E. Evaluation（10 题）

### E31. 评估系统怎么做到独立运行？

评估核心（evaluators/schemas/runner）不 import Runtime/RAG 任何类型——只认 Target 三行协议 run(input)→(output, trace, latency, error) 和 JSON。第三方 Agent 实现协议即可被测（ADR-012）。providers/ 是 V0.8 加的对照层，同样只依赖纯数据结构。

### E32. LLM-as-a-Judge 怎么缓解偏差？

温度锁 0；json_mode 结构化输出（解析失败如实报 error）；llm_judge 的 reason 落库供人工复核（Evaluation Lab 有人工判定通道，human_pass_rate 单独算）；对照 DeepEval（实验 B）提供外部基准。未做：位置/长度偏差的系统校正（局限）。

### E33. 为什么 exact_match 经常是错的评估器？

LLM 输出有自然变体、列表有顺序问题——RAG 场景 exact_match 会系统性低估。选评估器是建模决策：检索质量用 ranking 系（recall/mrr/ndcg），拒答用 contains+规则，开放问答用 llm_judge（`docs/modules/05` 记录过这个教训）。

### E34. DeepEval 集成的"真调用"怎么证明？

测试里脚本 Judge 按官方模板的 JSON 示例键（truths/claims/verdicts/reason）响应——走的是官方 prompt → 官方 schema 解析 → 官方打分公式；ToolCorrectnessMetric 官方执行两侧 54/54 判定一致。不是 import 个包然后自己算分冒充。

### E35. 四态 status 为什么必要？

skipped（评估器不可用）与 failed（跑分低）的工程含义完全不同——前者修环境后者修系统，混进 pass_rate 就是谎报。无密钥环境 LLM 指标 54/54 skipped、实验报告照常出、空缺如实标注——这是"评估可信"的底线。

### E36. 错误归因（Attribution）怎么做的？

启发式从 trace 推断：no_retrieval（各路无候选）/ low_rank（召回了但排 top_k 外）/ bad_args（工具参数错）/ budget / model_error / target_error，置信度 0.3-1.0 显式标注。归因回答"往哪改"：no_retrieval→修索引/分词，low_rank→修排序/reranker（`attribution.py`）。

### E37. 评估数据集怎么设计才有区分度？

六类问题对应不同机制主场：直接事实→BM25、同义改写→向量、多跳关系→GraphRAG、跨文档综合→检索策略、数值规则→计算与规则引擎、无答案→拒答。全用直接事实题测不出架构差异（`examples/enterprise_risk/datasets/`）。

### E38. 数据集质量怎么机器保证？

validate_dataset.py：字段完备性、类别配额、case_id 唯一、引用文档存在、**答案关键数字可溯**（数值归一化 74,800↔74800）、计算题操作数可溯（推导结果豁免）、无答案题必须有拒答标记、review_status 锁 auto-generated（不冒充人工黄金标注）。

### E39. 对照实验的公平性怎么保证？

同数据集同 top_k 同评估器；变量隔离（实验 B 用 expected 当 actual_output 隔离检索质量）；**可比范围声明**（内容可比/量纲不可比写进结果 JSON）；不可得数据标 unavailable/skipped 不填虚构值。

### E40. 重复执行（repeat）语义是什么？

非确定性目标重复执行直到通过或用尽，记最好情况——要测稳定性得看多次都通过的比例（known limitation，`modules/05`）。

## F. 工程与可观测（7 题）

### F41. 事件 seq 怎么保证跨恢复单调？

resume 从 `_last_seq(db)`（agent_events 最大 seq）续接 Emitter start_seq——暂停/恢复后事件树仍连续可排序（`runtime.py resume`；测试断言 seqs == sorted(seqs)）。

### F42. SQLAlchemy Session 的线程安全怎么处理？

四个场景：① SSE 执行线程开独立 Session（SessionLocal），不用请求作用域的；② 并行评估每个 case 独立 Session + Target（`runner.py _run_parallel`，结果按数据集原序返回）；③ 后台图谱构建任务独立 Session；④ autoflush=False 下同批去重需在内存做（DB 查询看不到未 flush 的行——graph_index attach 的真实坑）。

### F43. 异步接口为什么不能直接跑阻塞调用？

FastAPI 事件循环被同步 Gateway httpx 调用阻塞会饿死所有请求。三处处理：LightRAG 桥接 run_on_worker（asyncio.wrap_future 到专用循环）；同步调用方 run_sync（同循环收敛，避免重复 initialize_storages）；Judge a_generate 用 to_thread。

### F44. Windows 开发环境踩过什么坑？

① tiktoken BPE 词表被 core.autocrlf 转 CRLF——.gitattributes -text 字节级保护 + 重检出；② MCP 子进程测试剥离环境变量缺 SystemRoot 直接初始化失败 + text=True 用 GBK 解码 UTF-8 输出——继承本机 env + 显式 encoding="utf-8" 两端对齐；③ uv.lock 里 nano-vectordb>=1.2 在 PyPI 不存在（最高 0.0.4.3）——基线根本装不上，lock 重新生成。

### F45. 预算/成本计量怎么保持诚实？

三态：真实计量（usage 从 API response 读）、估算（estimate_tokens 中文按字保守偏高）、缺失（None）。不重复统计：LLM usage 在 llm_responded 记、评估延迟在 MetricResult 记，两者不交叉累加。评估 cost 未配价格表时 None——0 不等于"可计算"。

### F46. 前端怎么消费事件流？

Runs 列表/时间线（按迭代分组 parent 树）/Context Inspector 抽屉/Checkpoint 回放/HITL 审批按钮。V0.8：审批事件显示批次进度（n/m——恢复后继续其余工具）、search_graph 结果摘要（实体/关系/截断标记）、图谱索引状态面板（Knowledge Hub）。

### F47. MCP Server 的错误语义怎么分？

工具执行错误 → result.isError=true（工具级，模型能看到）；未知方法 → -32601 协议错误。混淆这两层会让 MCP 客户端把工具失败当协议崩溃（`mcp_server.py`；真实 stdio 子进程端到端测试）。

## G. 求职与展示（5 题）

### G48. 用三分钟介绍这个项目。

CogniGraph 是知识增强的 Agent 工程平台：自研 Agent Runtime（循环/Checkpoint/HITL/工具批次）、Context Engine（预算/压缩/Inspector）、RAG 引擎（BM25/向量/RRF，LightRAG 作为 GraphRAG 对照经统一协议接入）、Ontology（规则引擎确定性判定）、评估系统（自研指标 + DeepEval 官方对照）。核心方法论：**自研为主框架为对照，每个能力用实验证明价值**——刚完成的迭代修复了 HITL 批次丢失、SSE 与普通接口的 Guard 不一致、检索重复调用三个真实缺陷，全部 TDD 锁定；309 个测试 88% 覆盖，实验结果如实区分真数据与待密钥项。

### G49. 项目最得意的工程决策？

把"诚实"做成系统属性而不是口号：评估四态（skipped 不冒充通过）、实验 JSON 里显式可比范围声明、LightRAG 吞错后回查 doc_status、字段缺失留空不填 0。面试官深入追问任何一处都能落到具体代码——可验证的说辞本身就是工程能力证明。

### G50. 最大的教训？

LightRAG 的 aquery_data 信封结构：按直觉写扁平解析，测试全绿（空列表断言通过！）但实体全空——"全绿的测试可能是断言写弱了"。改成先写真实管道期望（实体必须命中晨曦控股）再修解析。TDD 有效的关键是断言强度，不是流程本身。

### G51. 当前最大的短板？

向量侧停留在 Hashing baseline——实验 A 无法证明 hybrid 价值；LightRAG 对照需要密钥环境补齐；图谱可视化只有表格没有节点图；评估样本量 60 不足统计显著。短板的共同点：都在"有密钥/更多数据"之后，而不在架构。

### G52. 下一步计划？

真 embedding 重跑实验 A（验证 hybrid 假设）→ 密钥环境补实验 B/C 全表 → LightRAG PG 存储后端（多进程）→ 文档类型感知的 reranker → 评估数据集扩到 200+ 并做人工复核标注。
