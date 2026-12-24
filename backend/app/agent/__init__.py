"""Agent Runtime：自研轻量有状态 Agent 循环。设计见 docs/modules/03-agent-runtime.md。

模块边界：
- runtime.AgentRuntime 是唯一入口；run() / resume()
- events.Event 是唯一副作用载体；Observability / Evaluation 只消费事件
- state.AgentState 必须 JSON 可序列化；Checkpoint 存的就是它
"""
