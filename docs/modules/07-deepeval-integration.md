# 模块设计 07 · DeepEval 集成（评估框架对照）

> V0.8。定位见 [../10-platform-vision.md](../10-platform-vision.md) §5.6。代码：`backend/app/evaluation/providers/`（base / native / deepeval_adapter / deepeval_model / registry）。
>
> 一句话：**自研评估核心零依赖不动，DeepEval 作为官方对照走同一 Provider 协议——同名指标在两个引擎里计算方法不同，分数差异本身就是要测的实验对象。**

## 1. 解决什么问题

自研评估器（faithfulness/QAG 变体等）没有外部基准——你怎么知道自己的实现对不对？两条路：人工标注（贵、慢）或官方框架对照（免费、快、但要解决"怎么接"）。选后者：DeepEval 是最完整的开源 LLM 评估框架（7 个 RAG/Agent 指标、自定义模型接口、活跃维护），把相同输入喂给两套引擎，分数相关性就是自研实现的效度证据。

## 2. Provider 协议

```plaintext
EvaluationSample（统一输入，纯数据）
    input / actual_output / expected_output / context / retrieval_context
    tools_called / expected_tools / trace / metadata
        │
        ├── NativeProvider ──→ evaluators.py 注册表（复用，零重复实现）
        └── DeepEvalProvider ──→ 官方 Metric + LLMTestCase（真调用，非名字模拟）
                │
        EvaluationProvider 协议：evaluate / supported_metrics / validate_config / get_metadata
                │
EvaluationResult（统一输出）
    provider / metric / score / threshold / passed / reason / details
    latency_ms / token_usage / cost / error / status
```

**四态 status**（评估结果不许只有布尔）：

| status | 语义 | 例子 |
| --- | --- | --- |
| passed | score ≥ threshold | faithfulness 0.9 ≥ 0.5 |
| failed | score < threshold | 0.3 < 0.5 |
| skipped | 前置条件不满足/评估器不可用 | 无检索上下文、无模型密钥、ToolCorrectness 无期望工具 |
| error | 评估器执行异常 | Judge 返回不可解析内容、框架抛错 |

skipped **不计失败也不冒充通过**——无密钥环境的 LLM 指标全部落在 skipped，实验报告照常出，空缺如实标注。

## 3. 关键设计决策

| 决策 | 理由 |
| --- | --- |
| 可选依赖组 `[deepeval]` | 基础服务零感知：import 失败时 provider 注册表不含 deepeval，`uv sync`（不带 extra）不装任何多余包 |
| 自定义 Judge Model（GatewayJudgeModel） | 评估模型复用 LLM Gateway：DeepSeek/通义千问路由、降级、成本统计一套；支持单独配置 judge task/model；`schema is not None → json_mode`；温度锁 0.0 |
| 逐指标核对 4.3.7 实际签名 | 不凭记忆调 API：FaithfulnessMetric(include_reason/strict_mode)、GEval(evaluation_params=SingleTurnParams 枚举)、ToolCorrectnessMetric(构造时即探测默认 OpenAI key——必须显式传 judge) |
| token/cost 诚实回填 | 官方聚合了 input/output_tokens 才回填；cost 未配价格表时保持 None——0 不等于"可计算" |
| ExperimentConfig.provider | 实验执行链（runner.py）按 provider 分流：native 走原注册表、deepeval 走统一协议——实验 B 只是换一个字段 |

## 4. Native ↔ DeepEval 指标映射表

| 指标 | native 实现 | deepeval 实现 | 已知差异 |
| --- | --- | --- | --- |
| faithfulness | QAG 三步：truths 抽取 → claims 抽取 → 逐 claim verdict（JSON） | 官方同思路独立实现，prompt/解析官方口径 | prompt 细节与 verdict 边界（borderline）不同 |
| answer_relevancy | statement-verdict 变体（逐句判相关性） | 反向生成问题 + embedding 相似度 | **方法学不同**，分数分布不同是预期结果 |
| contextual_relevancy | 检索块逐句与问题判相关 | 官方 QAG 变体 | 同上量级 |
| contextual_recall | expected 拆句逐条归因于上下文 | 官方同思路 | 阈值语义需对齐比较 |
| contextual_precision | AP 变体（rank 加权） | 官方 AP 变体 | 公式同族，LLM 判"有用"的口径不同 |
| g_eval | CoT 两步（生成步骤→按步骤打分） | 官方 GEval（criteria/evaluation_steps/rubric） | 官方支持 rubric，native 未做 |
| tool_correctness | 期望/多余/顺序三维加权 | 官方 ToolCorrectnessMetric | 最接近的确定性指标，实验 B 的对照锚点 |
| ranking/ndcg/exact_match/trajectory/llm_judge… | native 独有 | — | DeepEval 无对应或语义不同 |

**同名 ≠ 同义**：映射表的存在不是为了断言两边分数一致，而是为了解释为什么不一致。

## 5. 测试（`tests/test_deepeval_provider.py`）

官方框架**真实调用**（脚本 Judge 按官方模板的 JSON 示例键响应——truths/claims/verdicts/reason 四种 prompt 精确鉴别）：

- 官方 faithfulness 完整管道：TestCase 转换 → 官方 prompt → 官方 schema 解析 → 官方公式 → score=1.0/passed/reason 齐全
- 无密钥 → NoModelAvailable → skipped（不冒充通过）
- ToolCorrectness 真实执行（左右命中/错误两组）
- 框架异常 → error 态与 skipped 区分
- native/deepeval 同输入同输出结构（实验 B 基础）
- 映射表一致性（共享指标集 + native 独有集）

## 6. 局限与后续

- 未做并发评估的 DeepEval 兼容验证（官方 async_mode 与我们线程池的交互待测）
- Judge Model 的重试/限流依赖 Gateway 既有机制，未加 DeepEval 层面的额外控制
- ragas 预留位：registry 对未知 provider 的报错已包含提示语，集成时只需新增 adapter

## 7. 面试讲点

1. **为什么四态而不是布尔**：skipped 和 failed 的工程含义完全不同——"评估器没跑"修环境，"跑分低"修系统；混在一起 pass_rate 就是谎言。
2. **LLM-as-a-Judge 的可信度问题**：judge 也有偏差（位置偏差、长度偏差、自评偏差）——对照实验（实验 B）+ 人工复核（Evaluation Lab 已有 human review）+ 固定温度 0 是三道缓解。
3. **可选依赖的工程意义**：`uv sync`（最小）与 `uv sync --extra deepeval`（对照实验环境）是两个安装面——评估核心的可移植性不是口号，是依赖图的事实。
4. **自定义模型的官方契约坑**：ToolCorrectnessMetric 构造函数就会探测 OpenAI key——"确定性指标不需要模型"的直觉在 4.3.7 是错的，靠读签名而不是文档发现。
