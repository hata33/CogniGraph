# 模块设计 03 · Agent Runtime

> V0.2（第 1～2 周）。定位见 [../10-platform-vision.md](../10-platform-vision.md) §5.1。代码：`backend/app/agent/`。
>
> 一句话：**一个不依赖 LangGraph 的有状态 Agent 循环，所有副作用通过事件发出，状态可序列化、可 Checkpoint、可恢复。**

## 1. 设计目标

| 目标 | 含义 | 面试讲点 |
| --- | --- | --- |
| 可解释 | Runtime 的每个决策点都发出事件 | "Agent 为什么调了这个工具"能从事件序列回答 |
| 可恢复 | 任意迭代后进程崩溃，能从 Checkpoint 续跑 | Checkpoint 不是日志，是可执行的 state |
| 可控制 | Guard 在工具执行前拦截 | 预算、权限、幂等是 Runtime 的责任，不是 Prompt 的 |
| 可替换 | LLM、工具、存储、事件消费都是接口 | 换模型不动 Runtime；换 Redis 不动 Runtime |
| 可对照 | 同一个任务可以用 LangGraph 跑一遍 | 自研 vs 框架的实验对比（Evaluation System 的输入） |

## 2. 核心抽象

```plaintext
AgentRuntime
 ├── AgentState          可序列化状态：messages / scratchpad / iteration / status / pending_approval
 ├── Tool                name / description / parameters(JSON Schema) / handler / requires_approval
 ├── ToolRegistry        注册、按名发现；V0.5 加语义检索
 ├── ExecutionGuard      可组合策略：max_iterations / token_budget / allowlist / idempotency
 ├── CheckpointStore     save / load / list；V0.2 SQLite 表，接口留给 Redis / PG
 ├── EventSink           on_event(Event)；内存 / DB / SSE 三种实现
 └── LLM Gateway         现有 app/llm，扩展 tools 参数与 tool_calls 解析
```

### 2.1 AgentState

```json
{
  "messages": [
    {"role": "system", "content": "..."},
    {"role": "user", "content": "..."},
    {"role": "assistant", "content": null, "tool_calls": [{"id": "c1", "name": "query_db", "arguments": {"sql": "..."}}]},
    {"role": "tool", "tool_call_id": "c1", "content": "..."}
  ],
  "scratchpad": {"notes": "用户要 A 企业的风险，先查财务"},
  "iteration": 3,
  "status": "running",
  "pending_approval": null,
  "usage": {"prompt_tokens": 1200, "completion_tokens": 340, "llm_calls": 3, "tool_calls": 2}
}
```

- 必须能 `json.dumps`。Checkpoint 就是存这个。
- `status`：`running / waiting_human / completed / failed / max_iterations / budget_exceeded / blocked`
- `scratchpad` 是 Agent 的工作区（ReAct 风格的"Thought"放这里），与 `messages` 分开，便于 Inspector 分别展示

### 2.2 Tool 与 schema 生成

```python
@tool(name="query_financials", description="查询企业财务指标", requires_approval=False)
def query_financials(enterprise_id: str, period: str = "latest", metrics: list[str] | None = None) -> dict:
    """返回 {指标: 值}。"""
```

- 参数 schema 从 type hints 自动生成（`str → string`、`int → integer`、`list[str] → array`、`| None → nullable`），docstring 第一段进 description
- 也允许手写 `parameters=` 覆盖
- handler 返回任意 JSON 可序列化对象；Runtime 负责包装成 `tool` message
- **错误也是结果**：handler 抛异常 → Runtime 捕获 → 作为 `{"error": "..."}` 返回给模型，让模型自己决定重试或换路。只有 Guard 拦截才终止循环

### 2.3 事件模型（Observability 的数据基础）

```json
{"run_id": "r_01", "seq": 7, "ts": "...", "type": "tool_called",
 "data": {"tool": "query_financials", "arguments": {...}, "tool_call_id": "c1", "iteration": 2},
 "duration_ms": null, "parent": "iteration:2"}
```

| type | 时机 | 关键字段 |
| --- | --- | --- |
| `run_started` | run 开始 | task, agent_config |
| `iteration_started` | 每轮循环 | iteration |
| `context_assembled` | 调模型前（V0.5 Context Engine 填充） | token_count, sections |
| `llm_called` | 调模型前 | model, message_count |
| `llm_responded` | 模型返回 | content, tool_calls, usage, latency_ms |
| `guard_checked` | Guard 判定 | tool, allowed, reasons |
| `approval_requested` | 需要人工 | tool, arguments |
| `approval_received` | 人工回复 | approved, by |
| `tool_called` | 执行前 | tool, arguments |
| `tool_returned` | 执行后 | result, error, latency_ms |
| `checkpoint_saved` | 状态落库 | iteration |
| `run_completed` | 正常结束 | final_content, iterations, usage |
| `run_failed` | 异常终止 | error, failed_at |

`seq` 单调递增，`parent` 构成树（iteration → llm/tool），Trace Viewer 直接按这个画瀑布图。

## 3. 执行循环

```plaintext
run(task):
  state = new State(system_prompt, task)
  emit run_started
  loop:
    if state.iteration >= max_iterations: status = max_iterations; break
    state.iteration += 1
    emit iteration_started
    emit llm_called
    response = gateway.chat(state.messages, tools=registry.schemas())
    state.usage += response.usage
    emit llm_responded
    if not response.tool_calls:
      status = completed; final = response.content; break
    state.messages.append(assistant message with tool_calls)
    for call in response.tool_calls:
      verdict = guards.check(state, call)
      emit guard_checked
      if not verdict.allowed:
        if verdict.fatal: status = blocked/budget_exceeded; break loop
        else: tool_result = {"error": verdict.reason}     # 软拦截，告诉模型
      else:
        if tool.requires_approval:
          state.pending_approval = call; status = waiting_human
          checkpoint.save(state)
          emit approval_requested
          return                                           # 暂停，等 resume()
        tool_result = execute(call)
      state.messages.append(tool message)
    checkpoint.save(state)

resume(run_id, approved, by):
  state = checkpoint.load(run_id)
  assert state.status == waiting_human
  emit approval_received
  if approved: tool_result = execute(state.pending_approval)
  else: tool_result = {"error": "rejected by human"}
  state.messages.append(tool message)
  state.pending_approval = None; state.status = running
  continue loop
```

**为什么 approval 是"暂停 + 返回"而不是"阻塞等待"**：HTTP 请求不该挂几分钟等人审批；进程重启也不能丢状态。Checkpoint 就是合同。

## 4. Guard

可组合，`check(state, call) -> Verdict(allowed, fatal, reason)`。

| Guard | 规则 | fatal |
| --- | --- | --- |
| `MaxIterationsGuard` | iteration ≥ n | 是 |
| `TokenBudgetGuard` | cumulative tokens ≥ n | 是 |
| `ToolAllowlistGuard` | tool not in allowlist | 否（告诉模型换工具） |
| `IdempotencyGuard` | 同一 (tool, canonical args) 已成功执行过 | 否（返回缓存结果） |

软拦截（fatal=False）让模型有机会修正；硬拦截（fatal=True）直接结束 run。

## 4.5 Context Engine（骨架，V0.2）

Runtime 每次调模型前，`ContextPlanner.assemble(state.messages, registry, selection)` 决定模型看到什么。代码 `app/agent/context.py`。

```plaintext
messages ──► [system 原样]  ─┐
             [history 压缩] ─┼──► ContextBundle ──► gateway.chat(bundle.messages, tools=bundle.tools)
registry ──► [tools 筛选]   ─┘        │
                                      ├─ summary() → context_assembled 事件
                                      └─ summary() → state.context_snapshots[iteration]（进 Checkpoint，可回放）
```

| 能力 | 实现 |
| --- | --- |
| Token 估算 | `estimate_tokens`：中文按字、其他 4 字符/token，保守偏高。真实 tokenizer 留给 V0.5 按 model 配置 |
| 预算分配 | `TokenBudget(total)` 按 15/25/60 分给 system / tools / history；每次调用的预算，与累计 `token_budget` 是两回事 |
| 工具筛选 | `ToolSelection(strategy)`：`all` / `allowlist` / `tags`；超预算时按 schema 体积从小到大保留 |
| 历史压缩 | 三级：保留最近 `keep_recent` 条 → 更早的 tool 结果 compact 为一行摘要 → 还超就合并成一条 system 摘要 → 最近段 tool 结果截断 |
| 配对安全 | 压缩边界永远切在完整轮次（assistant(tool_calls) + 它的全部 tool 结果），否则 API 报错 |
| 可观测 | `context_assembled` 事件 + `state.context_snapshots`；`GET /api/agent/runs/{id}/context/{n}` 回放 |

**不做**（V0.5）：Evidence Ranking、Memory Retrieval、LLM 压缩（用模型总结历史）、Context Cache。

## 4.7 Agent Debugger 前端（Observability 工作台）

页面 `frontend/src/pages/AgentDebugger.tsx`，消费本模块的 5 个只读 API + resume：

- **Runs 列表**：状态筛选（待审批 / 完成 / 失败）、usage 概览
- **执行时间线**：事件按迭代分组（Timeline），每条事件有类型图标、摘要、耗时；`eventDesc()` 把每种事件的 data 翻译成人话
- **Context Inspector**：点某轮"上下文"→ 抽屉展示 ContextEngine 的 sections（token 分布、每段 kept/filtered/compacted/dropped 及原因）
- **Checkpoint 回放**：点某轮"回放"→ 该轮结束时 AgentState.messages——模型下一轮将看到的内容
- **HITL 审批**：waiting_human 状态的 Run 出现"审批 / 恢复"按钮，批准或拒绝（拒绝的错误会作为 tool message 喂回模型）

## 4.8 Agent Memory（长期记忆，V0.5 提前）

`app/agent/memory.py`：跨 run 的事实 / 偏好 / 结论存 `agent_memories` 表，检索复用 `rag.BM25Index`（千级记忆够用，量大换向量只换索引）。

- **写入**：Agent 调 `remember(content, kind)` 工具
- **读取**：① 显式 `recall_memory(query)` 工具；② run 开始时 Runtime 按任务自动召回 top-3，作为 `[长期记忆]` system 段插在主指令之后（`memory_recalled` 事件可观测）
- 与 scratchpad 分工：scratchpad 是 run 内工作区，memory 跨 run；记忆是显式写入的，不是对话历史的隐性沉淀（后者留给 Checkpoint 回放）

## 4.9 MCP Server（工具协议）

`app/mcp_server.py`：把 ToolRegistry 暴露为 MCP 服务器（JSON-RPC 2.0 over stdio，`python -m app.mcp_server`）。
支持 initialize / tools/list / tools/call / ping。任何 MCP 客户端都能接入平台工具——
「平台能力可被外部复用」的落点。错误语义按规范：工具执行错误放 result.isError=true（工具级），
未知方法才是协议错误 -32601。子进程端到端测试验证真实 stdio 交互。

## 4.10 Multi-Agent（子任务委派）

`app/agent/multi_agent.py`：`spawn_subtask` 工具把子任务交给受限子 Agent——
- 子 Agent 只用 subtools 白名单内的工具（最小权限），独立 system（subtask_prompt）
- 独立 scratchpad / 迭代预算（5 轮 / 2 万 token），防失控
- 事件按 run_id 隔离，Observability 用委派树（parent run → sub run）展示

与 Planning 的分工：Planning 拆"做什么"，spawn_subtask 解决"交给谁做"。

## 4.11 风险传导分析（Reasoning Engine 核心）

`app/ontology/propagation.py` + `POST /api/ontology/propagate`：
- 沿实例关系图 BFS 扩展（默认只看 causal_hypothesis / dependency——observed 关系如"控股"不是传导）
- 每个节点独立应用规则引擎（确定性判定），传导链回答"在哪一环触发了什么预警"
- 路径置信度 = 各段 confidence 连乘（衰减）；传导假设 ≠ 因果，结论由上游报告生成时降级措辞
- 路径内回边 = 传导环：记录警告并停止扩展；深度耗尽的节点仍检查回边
- 纯确定性计算，不走 LLM

## 5. Checkpoint

表 `agent_checkpoints(run_id, iteration, state JSON, created_at)`，联合主键 `(run_id, iteration)`。保留全部历史（便于回放"第 3 轮时 Agent 看到了什么"），不覆盖。

`CheckpointStore` 是 Protocol，V0.2 只做 `DBCheckpointStore`。

## 6. 与现有模块的关系

- **LLM Gateway**（`app/llm`）：扩展 `chat(..., tools=)`，返回 `tool_calls`。路由、降级、日志复用
- **Ontology**（`app/ontology`）：V0.2 把 `apply_rules` 和 `list_concepts` 注册为内置工具，让 Agent 能用规则引擎；这是 Ontology Engine → Agent 的第一个连接点
- **Observability / Evaluation**：只消费事件，不改 Runtime

## 7. V0.2 范围

**做**：State / Tool / Registry / Loop / Guard（4 种）/ Checkpoint / 事件（内存 + DB sink）/ HITL 暂停恢复 / Gateway tools 支持 / 内置工具（规则引擎、本体查询、计算器）/ API（run、resume、get trace）/ 测试

**不做**：Planning、Multi-Agent、MCP、Skills、Memory、Context Engine、SSE、前端

## 8. 面试讲点

1. **为什么自研不用 LangGraph**：LangGraph 的 StateGraph / Checkpointer / interrupt 概念都对，但面试要能解释"Agent 循环里每一步在做什么、状态长什么样、崩溃后怎么恢复"。自己写一遍（约 800 行）之后再用 LangGraph 做对照，两者都能讲。
2. **Checkpoint 和日志的区别**：日志是给人看的，Checkpoint 是可执行的 state——`resume()` 直接 `load()` 后继续循环。
3. **工具错误不终止循环**：模型看到 `{"error": ...}` 可以重试或换路；只有 Guard 的硬拦截才终止。这是"让 Agent 自己处理失败"和"防止 Agent 失控"的分界线。
4. **事件是唯一副作用**：Runtime 不直接写 Trace 表、不直接推 SSE，只调 `sink.on_event()`。Observability 和 Evaluation 是事件的两个独立消费者。
5. **HITL 为什么用暂停而不是阻塞**：可靠性和可扩展性——进程重启不丢、HTTP 不挂着、多实例部署时任意实例都能 resume。