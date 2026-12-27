# 面试准备 11 · 源码阅读指南与两周学习计划

## 源码阅读顺序（依赖从底向上）

| 顺序 | 模块 | 入口文件 | 阅读重点 | 配套文档 |
| --- | --- | --- | --- | --- |
| 1 | 状态与工具 | `app/agent/state.py` → `tools.py` | AgentState 可序列化设计；schema 从 type hints 生成；canonical_key | modules/03 |
| 2 | 执行循环 | `app/agent/runtime.py` | _loop → _process_batch（批次不变量）→ _finish；resume 的抢占与游标 | modules/03 §3 |
| 3 | Guard 与工厂 | `guards.py` → `factory.py` | Verdict 四元组；软硬拦截；RunConfig 单一事实来源 | modules/03 §4 |
| 4 | 上下文 | `context.py` | estimate_tokens；TokenBudget 三段；压缩的配对安全 | modules/03 §4.5 |
| 5 | 检索纯函数 | `rag/tokenizer.py` → `bm25.py` → `fusion.py` | CJK bigram；Okapi 公式；RRF | modules/04 |
| 6 | 检索编排 | `rag/retriever.py` → `service.py` | 首次召回收集原始分（去重修复）；工具注册 | modules/04 |
| 7 | 统一协议 | `rag/unified.py` | Provider 注册表；字段诚实；可比范围声明 | modules/08 |
| 8 | LightRAG 桥接 | `rag/lightrag_bridge.py` → `graph_index.py` | 四个坑（吞错/信封/命名空间/重复插入）；状态机 | modules/06 §4 |
| 9 | 评估核心 | `evaluation/schemas.py` → `evaluators.py` → `runner.py` | 三行协议；归因；provider_exec 分流 | modules/05 |
| 10 | Provider 对照 | `evaluation/providers/` | 四态；Judge Model 契约；官方指标映射 | modules/07 |
| 11 | 数据与实验 | `examples/enterprise_risk/` | 数据集校验器；三个实验运行器 | modules/09 |
| 12 | vendored 对照 | `vendor/lightrag/lightrag.py`（选读） | ainsert 管道；doc_status；aquery_data 信封 | — |

**读码方法**：每个模块先读文件头 docstring（设计意图）→ 找对应测试（行为规格）→ 对照模块文档的 ADR 编号。测试是这个项目的第二套文档。

## 应当亲手重写的练习

1. **Okapi BM25**（100 行）：`rag/bm25.py` 合上写——公式 IDF·tf(k1+1)/(tf+k1(1-b+b·|d|/avgdl))，写完跑 `test_bm25_formula_matches_okapi` 对答案。
2. **RRF**（30 行）：多列表融合 + 权重变体，`test_rag.py` 的排名断言验证。
3. **工具批次恢复**：把 `runtime.py _process_batch` 的游标推进遮住，自己重写，跑 `test_batch_*` 五个测试——会真正理解"暂停在批次中间"的所有边界。
4. **Guard 链**：实现一个新的 Guard（如"单工具调用次数上限"），三行协议接入——验证可扩展性是真实的。
5. **评估器**：实现一个新指标（如拒答准确率），注册表接入 + 对照 DeepEval 有无对应概念。

## 两周学习计划

**第一周（Runtime 与 RAG 主线）**

- D1-2：状态机 + 执行循环（源码 1-3）+ 手写练习 3
- D3：Context Engine（源码 4）——把 Context Inspector 打开对照代码读
- D4：BM25/RRF（源码 5）+ 手写练习 1、2
- D5：检索编排与去重修复（源码 6）——`git log -p 2b8aced` 看完整 TDD 过程
- D6-7：面试题 A/B/C 组（A1-A10、B11-B15、C16-C25）自问自答，答不出的回码

**第二周（GraphRAG 与评估主线）**

- D8-9：LightRAG 桥接与四个坑（源码 8）——`git log -p 1362612` + modules/06 §4；跑 `test_lightrag_integration` 观察真实管道日志
- D10：评估核心与归因（源码 9）
- D11：Provider 对照层（源码 10）——跑 experiment B 脚本看四态落盘
- D12：数据集工程（源码 11）——改坏一条答案跑校验器，看它怎么拦
- D13：实验复现：跑三个实验脚本，对照 docs/experiments 三份报告核对每个数字
- D14：模拟面试：09-interview-questions 52 题过一遍 + 01 介绍三层版本脱稿

## 项目技术亮点（自我陈述用）

1. 消息配对不变量的工程化维护（批次+游标+序列化往返恢复）
2. 评估四态与"诚实缺失"贯穿（skipped 不冒充通过；None 不填 0）
3. vendor 源码考古支撑的集成质量（四个坑全部测试锁定）
4. 评估核心零依赖的协议设计（Target 三行接任意 Agent）
5. TDD 修复真实缺陷的完整案例（检索去重：红→绿→验收表）

## 当前技术短板（被问到时如实说）

向量侧 Hashing baseline、LLM 对照实验待密钥重跑、图谱可视化只有表格、样本量不足统计显著、多进程 LightRAG 存储（PG 后端）未做——短板集中在"需要资源/数据"而不是架构，这是诚实且有利的位置。
