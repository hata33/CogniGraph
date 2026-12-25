# 模块设计 05 · Evaluation System（独立评估）

> V0.7（第 10～11 周，骨架提前完成）。定位见 [../10-platform-vision.md](../10-platform-vision.md) §5.6。代码：`backend/app/evaluation/`。
>
> 一句话：**评估核心不依赖 Runtime / RAG 的任何内部类型——只认 JSON 和一个三行协议，所以它能独立运行、能接其他项目。**

## 1. Observability 与 Evaluation 的边界

| | Observability | Evaluation |
| --- | --- | --- |
| 目标 | 知道发生了什么 | 判断执行得怎么样 |
| 数据 | 实际执行记录（agent_events） | 数据集、标准答案、运行记录 |
| 产出 | Trace / 快照 / 回放 | 评估报告 / 对比 / 归因 |

两者只通过 JSON 交互：Evaluation 读 `CaseResult.trace`（Runtime 事件摘要或 RetrievalTrace），不 import 任何 Runtime 类型。

## 2. 结构

```plaintext
app/evaluation/
  schemas.py     Case / Dataset / ExperimentConfig / CaseResult / ExperimentResult（纯 dataclass）
  evaluators.py  Evaluator 协议 + 6 种实现 + 注册表
  targets.py     Target 协议 + RAG / Agent / Function 适配器（唯一接触其他模块的地方）
  runner.py      批量执行 + 聚合（pass_rate / per_tag / p50 / p95 / attribution_counts）
  attribution.py 错误归因：no_retrieval / low_rank / wrong_tool / budget / …
  service.py     Dataset / Experiment CRUD + compare + 合成数据集
  models.py      evaluation_datasets / evaluation_experiments（结果整体存 JSON）
```

**Target 协议**（接入第三方 Agent 只需实现这三行）：

```python
def run(case_input) -> TargetOutput(output, trace, latency_ms, error)
```

## 3. 评估器

| type | 语义 | passed 判定 |
| --- | --- | --- |
| `exact_match` | 输出与期望严格相等（归一化空白/大小写/列表排序） | 相等 |
| `contains` | 期望子串/列表命中输出；`all_required` 控制全命中还是 ≥50% | 按模式 |
| `rule_based` | 条件树（复用 `ontology.rules.evaluate`，facts 含 output/expected/trace） | 条件成立 |
| `semantic_similarity` | Hashing 余弦 baseline，阈值判定 | cos ≥ threshold |
| `trajectory` | Agent 轨迹：expected_tools 全命中、forbidden 不出现、轮次不超限 | 全部满足 |
| `composite` | 子评估器加权平均；passed = 子评估器全过 | 全过 |
| `ranking` | RAG 排序指标：recall / precision / mrr / hit_rate，@k 截断 | recall / hit_rate ≥1.0 通过；precision / mrr 不判定 |
| `llm_judge` | 模型裁判 0~1 分（criteria 评分标准，json_mode 输出 score+reason） | ≥0.5 通过；无模型时跳过（passed=None）不计失败 |

**重要教训（来自冒烟测试）**：`exact_match` 对 RAG 目标太严格——多命中一个 chunk 即失败。RAG 场景推荐 `rule_based`（检查期望 id 在输出里）或后续专门的 Recall@K 评估器。评估器可组合正是为了这种场景换评估器不换框架。

LLM-as-a-Judge 已实现基础版：`llm_judge` 评估器经 Gateway 调模型打分，理由随 Score.detail 落库供人工复核校准；无密钥环境自动跳过、不把实验判为失败。人工评分已提供 API 与 Evaluation Lab 界面按钮：human_passed 与机器判定并存，human_pass_rate 单独计算。

并行执行：`ExperimentConfig.max_workers > 1` 时用线程池并发跑 case（agent 目标强制串行——有状态、DB 写入、HITL 暂停）；SQLAlchemy Session 非线程安全，每个 case 建独立 Session 与 Target，结果按数据集原始顺序返回。大负载改走 Celery Worker，Runner 接口不变。

**未做**：NDCG 已做（二元相关性）；剩余：数据集版本管理。

## 4. 错误归因

| category | 含义 | 判定依据 |
| --- | --- | --- |
| `no_retrieval` | 各路都没有候选 / 期望 chunk 压根没召回 | trace 的 candidates / fused / hits |
| `low_rank` | 召回了但排在 top_k 外 | hits 含期望 id 但 output 不含 |
| `bad_args` | 工具调了但参数错 | tool_returned is_error |
| `budget` | 轮次 / 预算耗尽 | run status |
| `model_error` | 模型未配置 / 网关失败 | error 信息 |
| `target_error` | 被测对象抛异常 | error |

归因的置信度是启发式（0.3~1.0），用途是把"失败"分成可操作的几类，不是精确诊断。`per_tag` 聚合让"哪类题错得多"一眼可见。

## 5. 实验流程

```plaintext
POST /api/eval/datasets（或 /datasets/synthesize 从当前索引生成冒烟集）
POST /api/eval/experiments/run  {dataset_id, target_type, target_config, evaluators[], repeat}
GET  /api/eval/experiments?dataset_id=…
POST /api/eval/compare {experiment_ids[], labels[]} → 对比表 + gap + per_evaluator + best
```

`compare` 输出每行相对最优的 `pass_rate_gap / mean_score_gap`，并按 evaluator 拆分——回答"hybrid 比 bm25 好在哪、差在哪个评估器"。

合成数据集（`synthesize`）从当前索引每个 chunk 抽一个 bigram 作为 query、期望命中该 chunk。**它是流程验证集不是能力评测集**：query 直接来自文档，检索不到说明索引坏了。

## 6. V0.7 范围

**做**：6 种评估器、3 种 Target、批量执行、聚合、归因、对比、CRUD、合成数据集、API。

**不做**：并行执行（Celery 引入时）、LLM-judge、人工评分界面、统计显著性检验（bootstrap）、数据集版本管理、专门的 Recall@K / MRR 评估器。

## 7. 面试讲点

1. **为什么评估核心零依赖**：可移植性是评估系统的第一需求——能测自己才能测别人。Runtime 事件、RAG trace 都是 JSON，评估器只看字段不引类型。
2. **为什么 exact_match 经常是错的**：LLM 输出有自然变体，列表输出有顺序问题；open-ended 任务用 exact_match 会系统性低估。选评估器本身就是一次建模决策。
3. **归因的价值**：pass_rate 告诉你"多差"，归因告诉你"往哪改"。no_retrieval → 修索引/分词；low_rank → 修排序/reranker；bad_args → 修工具描述。没有归因的评测只是个分数。
4. **repeat 的语义**：非确定性目标（LLM）重复执行直到通过或用尽次数，记录的是最好情况；要测稳定性应该看多次都通过的比例（后续版本）。