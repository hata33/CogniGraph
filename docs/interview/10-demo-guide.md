# 面试准备 10 · 演示指南（现场 Demo 流程）

## 演示前检查清单

```bash
cd backend && uv sync --extra deepeval && uv run alembic upgrade head
# 无密钥演示模式完全可用（如下标注）；有 DEEPSEEK_API_KEY 效果更佳
uv run python -m examples.enterprise_risk.scripts.import_documents --index-mode native
uv run python -m examples.enterprise_risk.scripts.validate_dataset   # 数据集健康
uv run uvicorn app.main:app --port 8000 &
cd ../frontend && pnpm dev   # http://localhost:5173
```

## 五分钟演示流（无密钥版）

1. **Knowledge Hub（1min）**：粘贴文本入库 → 12 份虚构文档已就绪 → 指出图谱索引面板（index_mode 三态）。
2. **RAG Playground（1.5min）**：检索"资产负债率超过多少算高风险"——BM25/向量/Hybrid 三模式命中与 trace；切 LightRAG 引擎展示**诚实空态**（无密钥 warning 如实显示，不是白屏或假数据）——这一步本身是卖点：**讲清 LightRAG 检索前要 LLM 做关键词抽取这个反直觉事实**。八方案并排对照页看 per_tag 数据。
3. **Agent Debugger（1.5min）**：跑一个带审批的任务（如"计算 7*6 然后发邮件"）→ waiting_human → 时间线展开：guard_checked/context_assembled/tool 事件 → 审批批准 → 续跑完成。指着事件树讲 seq/parent 结构与"事件是唯一副作用"。
4. **Evaluation Lab（1min）**：跑实验 → pass_rate/归因/per_tag → 指出评估框架下拉（Native/DeepEval，providers API 实时读取版本）。

## 十分钟加深流（有密钥版增补）

5. **多工具审批批次**：构造一轮两个工具调用（一个需审批一个不需要）→ 暂停时展示事件里的 batch 信息（1/2）→ 批准 → 指出剩余工具自动补跑、消息配对完整。然后讲 at-least-once 与幂等键。
6. **图谱检索**：`--index-mode dual` 建 risk-graph 后，Agent Debugger 问"哪些企业存在担保关系"→ 时间线里 search_graph 的实体/关系/截断标记。
7. **实验数据页**：展示 docs/experiments/results/ 三个 JSON——重点讲 skipped/unavailable 的语义（为什么这些空格是可信度的一部分）。

## 高频追问的演示锚点

| 追问 | 现场动作 |
| --- | --- |
| "消息配对怎么保证的" | 打开 checkpoint 回放（iteration 2），指 assistant.tool_calls 与 tool 消息一一对应 |
| "上下文里到底有什么" | Context Inspector 抽屉：sections 的 kept/compacted/dropped 与 token 分布 |
| "检索为什么调了两次" | 展示 test_rag.py 的调用计数测试（1/0、0/1、1/1）+ git log 讲修复过程 |
| "评估怎么证明靠谱" | experiment_b.json：tool_correctness 两侧 54/54 一致；讲四态 |
| "DeepEval 是真接了吗" | providers API 返回 deepeval_version；test_deepeval_provider.py 讲官方模板 JSON 契约 |

## 翻车预案

- 后端起不来：alembic 未跑（最常见的现场事故）；端口占用换 8001（VITE_API_BASE 指过去）
- LightRAG 演示报 NoModelAvailable：这是正确行为——顺势讲"诚实失败"设计，别慌
- 前端白屏：pnpm build 是否通过 / API BASE 是否对
- 数据丢了：重跑 import_documents（幂等，已存在的跳过）
