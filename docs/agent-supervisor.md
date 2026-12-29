# Supervisor 多 Agent 编排

启动 CogniGraph 后端并配置模型，在 FastAPI /docs 中找到 POST /api/agent/supervisor。该同步接口一次返回完整结果，不改变已有 /run 与 /stream 的行为。

## 自动规划

请求正文

```json
{
  "task": "从知识库和本体分别梳理供应商准入条件，列出冲突和依据。",
  "tool_allowlist": ["search_knowledge", "get_rules"],
  "max_concurrency": 2
}
```

未提供 plan 时，主管用 planning 路由生成任务图。模型根据目标决定人数。手工指定 plan 时跳过生成步骤。两种模式都会在执行前检查依赖、环路和工具授权。

## 固定分工

下例让两名成员并行计算，第三名成员读取两份结果并复核。主管最后综合交付。

```json
{
  "task": "甲订单3件单价20，乙订单4件单价15，计算总价。",
  "tool_allowlist": ["calculator"],
  "plan": {
    "workers": [
      {"id":"a","role":"甲订单核算员","task":"计算甲的小计","criteria":"列出算式和金额","tools":["calculator"]},
      {"id":"b","role":"乙订单核算员","task":"计算乙的小计","criteria":"列出算式和金额","tools":["calculator"]},
      {"id":"check","role":"复核员","task":"核对两份小计并相加","criteria":"列出两份小计和合计","depends_on":["a","b"]}
    ]
  }
}
```

Python 入口可在 backend 下调用

```python
from app.agent.supervisor import Supervisor, SupervisorRequest
from app.api.routes.llm import get_gateway

report = Supervisor(get_gateway).run(SupervisorRequest(task="比较事件驱动与同步工作流的适用条件"))
print(report["status"], report["final_content"])
```

## 运行约定

- 每个请求支持 1 至 8 个 Worker，默认并发 3，上限 4。每个 Worker 使用独立的数据库会话和 Runtime，配置 5 轮、20000 token。规划、复核、修订及汇总另计。同步接口不保存团队断点，所有接口均无全局预算。
- tool_allowlist 默认空。可选范围见 app/agent/supervisor.py 的 READ_TOOLS。每个 Worker 的 tools 默认也为空，必须是请求授权范围的子集。不可递归调用 spawn_subtask。ontology_version_id 可指定本体版本。
- verify 默认 true。每个 Worker 交付前独立检查，最多一次无工具修订。复核基于提交的文本，无法主动查询外部事实。关闭验证时直接使用成功的 Worker 答案。最终汇总无额外验收。
- 返回 plan、workers、status 和 final_content。workers 按 id 索引，run_id 可用于查询原始 Worker 轨迹，复核后的答案以返回的 answer 为准。只向下游传递直接依赖的答案。
- 只有 completed 可交付。任一成员失败或汇总失败时返回 incomplete，保留已完成结果，final_content 为空。依赖失败的成员标为 skipped，无依赖关系的成员继续。needs_review 仅标记人工复核需求。
- 手工计划不合法返回 HTTP 422，自动生成的非法计划返回 502。测试可运行 python -m pytest tests/test_supervisor.py。

## 可恢复的后台运行与工作台

在 backend 下运行 python -m alembic upgrade head 后启动后端。前端打开 /supervisor，填写目标、设置并发与工具，按需展开任务图 JSON。点击启动新任务后，地址栏中的 run 参数可用于刷新或重新打开本次运行。历史下拉框展示最近 30 次运行。

相对于 /api/agent/supervisor 的接口如下。

| 方法 | 路径 | 功能 |
| --- | --- | --- |
| GET | /tools | 可授权的工具名 |
| POST | /runs | 请求体同同步接口，返回 202 和运行 id |
| GET | /runs | 最近的运行摘要 |
| GET | /runs/{id} | 当前状态、计划、成员进度与结果 |
| GET | /runs/{id}/events | SSE 快照，约每秒检查一次，状态变化时发送，暂停或结束时断开 |
| POST | /runs/{id}/pause | 停止接受当前批次的写入 |
| POST | /runs/{id}/resume | 复用已完成成员，重跑剩余任务或仅重试汇总 |
| POST | /runs/{id}/resume?replan=true | 参考上一轮的计划和失败信息重新规划，重跑所有成员 |

同步 /api/agent/supervisor 不写团队快照。后台使用进程内任务，保存最近一次团队快照，非完整历史事件日志。进程意外退出后，如显示仍在执行，先暂停再恢复。暂停不撤回在途模型请求，已开始的 Worker 可能继续消耗资源并产生自己的运行记录。旧批次不能提交新的团队结果。恢复和重新规划仅允许 paused、incomplete 或 failed 状态，重复操作返回 409。重新规划会替换团队快照。

运行测试可用 python -m pytest tests/test_supervisor_runs.py tests/test_supervisor.py。

