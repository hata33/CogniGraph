# 实验 03 · Ontology + LightRAG + Agent 协同（业务闭环）

> V0.8 实验 C。运行器：`--exp c`。结果骨架：`results/experiment_c.json`（manual-required：需真实模型密钥与已建图谱，本环境不自动执行，不假装跑过）。

## 1. 业务场景

> **"某集团有哪些存在债务风险的投资企业？这些企业之间是否存在关联担保关系？请给出风险等级、预警原因、计算依据和制度引用。"**

虚构语料的黄金路径（答案可从 12 份文档人工推导验证）：
- 高风险企业：晨曦新能源（负债率 78.0% + 收入 -29.9%）、云岭新材料（负债率 78.4%）；晨曦融资租赁适用金融行业标准不触发（第二十一条）
- 担保链：晨曦新能源 → 晨曦精密制造 → 云岭新材料（两跳）
- 风险等级判定依据：《对外投资管理办法》第五条（一）（二）、第十五条（担保余额超净资产 50% 需单独披露）

## 2. 完整执行链（九步）

| 步骤 | 引擎 | 期望行为 |
| --- | --- | --- |
| 1 | Ontology | 解析 Enterprise/负债率/担保概念，激活第五条/第十二条/第十五条规则 |
| 2 | LightRAG | search_graph(local) 检索担保链：新能源→精密→云岭 |
| 3 | Native RAG | search_knowledge 获取财报数字与制度原文 |
| 4 | Calculator | 验证 74,800/96,000=77.9%>75%、担保占比 2,000/净资产>50% |
| 5 | Rule Engine | apply_rules(facts) → HIGH（第五条命中） |
| 6 | Agent Runtime | 编排上述工具；对外报送动作挂 HITL 审批 |
| 7 | Context Engine | 检索证据注入 Evidence 段 + Token 预算截断（search_graph budget_tokens） |
| 8 | Agent Debugger | 完整轨迹：检索→计算→规则→审批→生成 |
| 9 | Evaluation | trajectory（期望工具链）+ tool_correctness + llm_judge（结论质量） |

## 3. 异常场景矩阵（每个场景都有明确预期行为）

| 场景 | 预期 |
| --- | --- |
| 财务数据缺失 | 规则引擎 missing_attrs 显式报告（ADR-006：缺失≠未触发） |
| 制度版本冲突 | Ontology 版本状态机：published 只读，draft 不进运行时 |
| 文档证据冲突（78.0% vs 78.4%） | 检索双证据并列呈现，由 Agent 标注归属企业 |
| 模型错误选择工具 | Guard 软拦截 → error 喂回 → 模型自纠；SSE 与 /run 行为一致（M1.1 契约） |
| 图谱索引不可用 | search_graph 返回结构化 error → Agent 降级 search_knowledge |
| Token 预算耗尽 | TokenBudgetGuard 硬拦截 budget_exceeded，checkpoint 保留现场 |
| 人工拒绝审批 | rejected 错误作为 tool 消息继续批次（M1.2：拒绝后剩余工具照常执行） |

## 4. 运行方式（密钥环境）

```bash
# 1) 配置 DEEPSEEK_API_KEY / DASHSCOPE_API_KEY，启动后端
# 2) 导入语料并建图
cd backend
uv run python -m examples.enterprise_risk.scripts.import_documents --index-mode dual --graph-index risk-graph
# 3) Agent Debugger 用场景提问，审批环节走 HITL
# 4) 对该 run 做轨迹评估（Evaluation Lab：trajectory + tool_correctness + llm_judge）
uv run python -m examples.enterprise_risk.scripts.run_experiments --exp c   # 记录执行结果
```

## 5. 工程验证状态

执行链的**每个环节**已在本环境用真实组件验证（非 mock）：本体规则引擎单测、search_graph 真实 LightRAG 管道测试（test_lightrag_integration）、批次审批/预算耗尽/拒绝恢复的 Runtime 契约测试（test_agent_runtime/test_agent_api）。缺的只是端到端串联跑一次真模型——这是密钥环境的一次演示操作，不是未完成的工程工作。
