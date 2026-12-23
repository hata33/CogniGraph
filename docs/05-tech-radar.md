# 05 · 技术热点评估与参考项目

技术热点和真正值得投入的技术并不完全相同。下面按「对项目的价值」而不是「热度」排序。

## 1. GraphRAG — 优先级：极高

将传统 RAG 与知识图谱结合，重点解决跨文档、多跳关系、全局知识总结问题。

参考：Microsoft GraphRAG — <https://github.com/microsoft/graphrag>

## 2. OpenClaw / Agent Harness — 优先级：高

研究 Agent 如何获得工具、记忆、运行环境和持续执行能力。对应本项目：具有工具权限、执行记录和沙箱的 Agent Runtime。

参考：OpenClaw — <https://github.com/openclaw/openclaw>

## 3. Multi-Agent / Agent Team — 优先级：高

研究多个智能体之间的任务分解、角色分工、协作、冲突处理和结果汇总。重点不是 Agent 数量，而是协作是否真的提高任务完成率——因此需要评测数据支撑。

## 4. MCP + A2A — 优先级：高

- MCP 解决 Agent 如何调用工具
- A2A 解决 Agent 如何与其他 Agent 协作

计划：把本体查询、知识检索、财务分析封装成 MCP 工具，再做跨 Agent 通信实验。

参考：A2A 协议 — <https://a2a-protocol.org/>

## 5. Multimodal RAG — 优先级：中高

不只理解文本，还要理解 PDF 中的表格、图片、流程图、图表。尤其适合企业文档知识库。

## 参考项目与阅读材料

| 资料 | 用途 |
| --- | --- |
| [Tencent/WeKnora](https://github.com/Tencent/WeKnora) | 研究一个成熟的知识智能平台有哪些模块（RAG、Agent、Wiki、知识图谱、MCP、沙箱、可观测性） |
| [LangGraph](https://github.com/langchain-ai/langgraph) | Agent 状态机 |
| [Qwen-Agent](https://github.com/QwenLM/Qwen-Agent) | 国内模型生态的 Agent 框架 |
| [MCP 规范](https://modelcontextprotocol.io/) | 工具与上下文接入协议 |
| [A2A 协议](https://a2a-protocol.org/) | Agent 间协作协议 |
| [Microsoft GraphRAG](https://github.com/microsoft/graphrag) | GraphRAG 参考实现 |
| [Ragas](https://github.com/explodinggradients/ragas) | RAG 评测 |
| [Langfuse](https://github.com/langfuse/langfuse) | 可观测性 |

关于 WeKnora：用来判断成熟平台应该有哪些模块，**不要直接照抄**。本项目的差异化是「本体驱动的知识理解和可验证推理」。

> 注：原方案中还提到若干行业报告与论文（Agent 行业发展报告、多智能体编排框架综述、AI DC 白皮书等），链接尚未逐一核实，暂不收录；核实后再补充到本文件。
