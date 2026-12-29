"""RuntimeFactory：Agent Runtime / Guard 的唯一构建入口。

背景（V0.8 M1.1）：此前 /run、/stream、/resume、AgentTarget 四处各自构建
Guard 与 RunConfig，语义互相矛盾——SSE 用默认 Guard 跑用户参数的 cfg，
resume 丢 allowlist / temperature / tags，评估目标的 allowlist 只影响展示
不影响执行权限。修复原则：

1. **RunConfig 是单一事实来源**：Guard 从 cfg 派生，展示过滤也从 cfg 派生；
2. **展示 ≠ 执行**：ToolSelection 决定模型看到哪些工具 schema（软性引导），
   ToolAllowlistGuard 决定哪些工具真的能执行（硬性权限）。两者同源但独立生效；
3. **None 与空集语义不同**：tool_allowlist=None → 全部工具；set() → 全部禁用；
4. **配置全量持久化**（RunConfig.to_persist/from_persist）：resume 按原配置续跑，
   registry 按 ontology_version_id 重建。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.agent.builtin_tools import default_registry
from app.agent.checkpoint import DBCheckpointStore
from app.agent.guards import GuardChain, IdempotencyGuard, MaxIterationsGuard, TokenBudgetGuard, ToolAllowlistGuard
from app.agent.runtime import AgentRuntime, RunConfig
from app.llm.gateway import LLMGateway


def build_guard_chain(cfg: RunConfig) -> GuardChain:
    """执行权限链。cfg 驱动，各处构建结果一致——/run 与 /stream 契约一致的基础。

    - MaxIterations / TokenBudget：始终从 cfg 构建（硬拦截）；
    - ToolAllowlist：cfg.tool_allowlist is not None 时启用。None=全部，空集=全禁；
    - Idempotency：cfg.idempotency 为 True 时启用。
    """
    guards = [
        MaxIterationsGuard(limit=cfg.max_iterations),
        TokenBudgetGuard(limit=cfg.token_budget),
    ]
    if cfg.tool_allowlist is not None:
        guards.append(ToolAllowlistGuard(allow=set(cfg.tool_allowlist)))
    if cfg.idempotency:
        guards.append(IdempotencyGuard())
    return GuardChain(*guards)


def build_registry(db: Session | None, cfg: RunConfig):
    """按配置构建工具注册表。ontology_version_id 决定本体工具绑定哪个版本。"""
    return default_registry(db, version_id=cfg.ontology_version_id)


def build_runtime(
    db: Session | None,
    cfg: RunConfig,
    *,
    gateway: LLMGateway | None = None,
    agent_name: str = "default",
    **runtime_kwargs,
) -> AgentRuntime:
    """统一构建入口。/run、/stream、/resume、评估目标都走这里。"""
    from app.api.routes.llm import get_gateway

    return AgentRuntime(
        gateway or get_gateway(),
        build_registry(db, cfg),
        guards=build_guard_chain(cfg),
        checkpoint=DBCheckpointStore(db) if db is not None else None,
        agent_name=agent_name,
        **runtime_kwargs,
    )


def request_to_config(body) -> RunConfig:
    """API 请求体（RunRequest/StreamRunRequest）→ RunConfig。

    请求体的 `task` 字段是用户 prompt（rt.run 的第一个参数），不是 Gateway 路由任务名；
    ontology_version_id 只影响 registry 构建，随 cfg 持久化供 resume 重建。
    """
    data = body.model_dump(exclude={"task", "ontology_version_id"})
    cfg = RunConfig(task="agent", **data)
    if hasattr(body, "ontology_version_id"):
        cfg.ontology_version_id = body.ontology_version_id
    return cfg.normalized()
