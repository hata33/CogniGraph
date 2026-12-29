"""Agent Runtime 核心：有状态的工具调用循环，HITL 暂停/恢复，事件发出，Checkpoint。

不依赖 LangGraph。设计见 docs/modules/03-agent-runtime.md §3。

用法：
    rt = AgentRuntime(gateway, registry, guards=GuardChain(...), checkpoint=store, sink=sink)
    result = rt.run(task="...", db=db)                 # 跑到结束或等待人工
    if result.status == STATUS_WAITING_HUMAN:
        result = rt.resume(run_id, approved=True, by="boss", db=db)
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.agent.checkpoint import AgentRun, CheckpointStore
from app.agent.context import ContextPlanner, TokenBudget, ToolSelection
from app.agent.events import (
    APPROVAL_RECEIVED,
    APPROVAL_REQUESTED,
    CHECKPOINT_SAVED,
    CONTEXT_ASSEMBLED,
    EVIDENCE_ATTACHED,
    GUARD_CHECKED,
    ITERATION_STARTED,
    LLM_CALLED,
    LLM_RESPONDED,
    MEMORY_RECALLED,
    PLAN_CREATED,
    RUN_COMPLETED,
    RUN_FAILED,
    RUN_STARTED,
    SKILL_ACTIVATED,
    TOOL_CALLED,
    TOOL_RETURNED,
    CompositeSink,
    Emitter,
    EventSink,
    InMemorySink,
)
from app.agent.guards import GuardChain
from app.agent.memory import recall_prompt
from app.agent.planning import make_plan, plan_system_section
from app.agent.skills import SkillRegistry
from app.agent.state import (
    STATUS_BLOCKED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_WAITING_HUMAN,
    AgentState,
    new_state,
)
from app.agent.tools import ToolRegistry, UnknownTool
from app.llm.gateway import LLMGateway, ToolCall
from app.llm.registry import RegistryError
from app.llm.router import NoModelAvailable

DEFAULT_SYSTEM_PROMPT = (
    "你是一个善于使用工具的助手。需要外部信息或执行操作时调用工具；"
    "工具返回 error 时分析原因，可以换参数重试或换工具；信息足够时直接给出最终回答。"
)


@dataclass
class RunConfig:
    max_iterations: int = 10
    token_budget: int = 50_000
    tool_allowlist: set[str] | None = None  # None = 全部；空集 = 全部禁用（V0.8 起二者语义不同）
    idempotency: bool = True
    task: str = "agent"  # Gateway 路由任务名（注意：不是用户 prompt）
    temperature: float = 0.2
    # Context Engine
    context_budget: int = 12_000  # 每次模型调用的上下文 token 预算（与累计 token_budget 是两回事）
    keep_recent: int = 6
    tool_tags: set[str] | None = None  # 只给带这些 tag 的工具；None = 全部
    plan_first: bool = False  # 先规划后执行（planning 模型调用，失败降级普通循环）
    skill: str | None = None  # 激活的 Skill（工具白名单 + 方法论提示）
    tool_auto: bool = False  # Context Engine Tool Retrieval：按任务相关性自动选工具
    max_tools: int = 8  # auto 模式下保留的工具数上限
    ontology_version_id: int | None = None  # 本体工具绑定的版本；resume 时据此重建 registry

    # ---- 持久化（V0.8：全字段快照，resume 完整还原的保证） ----

    _PERSIST_FIELDS = (
        "max_iterations",
        "token_budget",
        "tool_allowlist",
        "tool_tags",
        "tool_auto",
        "max_tools",
        "idempotency",
        "task",
        "temperature",
        "context_budget",
        "keep_recent",
        "plan_first",
        "skill",
        "ontology_version_id",
    )

    def to_persist(self) -> dict[str, Any]:
        """RunConfig → AgentRun.config JSON。set 转 sorted list（JSON 不支持 set）。"""
        d = {f: getattr(self, f) for f in self._PERSIST_FIELDS}
        d["tool_allowlist"] = sorted(self.tool_allowlist) if self.tool_allowlist is not None else None
        d["tool_tags"] = sorted(self.tool_tags) if self.tool_tags is not None else None
        return d

    @classmethod
    def from_persist(cls, data: dict[str, Any] | None) -> RunConfig:
        """AgentRun.config JSON → RunConfig。旧记录缺字段时回退默认值。"""
        if not data:
            return cls()
        kwargs: dict[str, Any] = {}
        int_fields = {
            "max_iterations",
            "token_budget",
            "context_budget",
            "keep_recent",
            "max_tools",
            "ontology_version_id",
        }
        bool_fields = {"idempotency", "tool_auto", "plan_first"}
        set_fields = {"tool_allowlist", "tool_tags"}
        for f in cls._PERSIST_FIELDS:
            v = data.get(f)
            if v is None:
                continue
            if f in set_fields:
                kwargs[f] = set(v)
            elif f in int_fields:
                kwargs[f] = int(v)
            elif f in bool_fields:
                kwargs[f] = bool(v)
            else:  # task / temperature / skill
                kwargs[f] = v
        return cls(**kwargs)

    def normalized(self) -> RunConfig:
        """请求层入口统一清洗：set 类型收敛 + 数值边界钳制（原地修改后返回）。"""
        self.tool_allowlist = set(self.tool_allowlist) if self.tool_allowlist is not None else None
        self.tool_tags = set(self.tool_tags) if self.tool_tags is not None else None
        self.max_iterations = max(1, int(self.max_iterations))
        self.token_budget = max(1, int(self.token_budget))
        self.context_budget = max(1, int(self.context_budget))
        self.keep_recent = max(0, int(self.keep_recent))
        return self


@dataclass
class RunResult:
    state: AgentState
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def status(self) -> str:
        return self.state.status

    @property
    def final_content(self) -> str | None:
        return self.state.final_content

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.state.run_id,
            "status": self.state.status,
            "iteration": self.state.iteration,
            "final_content": self.state.final_content,
            "error": self.state.error,
            "usage": self.state.usage.__dict__,
            "pending_approval": self.state.pending_approval,
        }


class AgentRuntime:
    def __init__(
        self,
        gateway: LLMGateway,
        registry: ToolRegistry,
        *,
        guards: GuardChain | None = None,
        checkpoint: CheckpointStore | None = None,
        sink: EventSink | None = None,
        agent_name: str = "default",
        system_prompt: str | None = DEFAULT_SYSTEM_PROMPT,
        planner: ContextPlanner | None = None,
        memory: Any | None = None,  # MemoryStore；跨 run 长期记忆
        skills: SkillRegistry | None = None,
        evidence_provider: Any | None = None,  # callable(task) -> [Hit]；RAG 证据预取
    ) -> None:
        self.gateway = gateway
        self.registry = registry
        self.guards = guards or GuardChain()
        self.checkpoint = checkpoint
        self._sink = sink
        self.agent_name = agent_name
        self.system_prompt = system_prompt
        self.planner = planner or ContextPlanner()
        self.memory = memory
        self.skills = skills or SkillRegistry()
        self.evidence_provider = evidence_provider

    # ---------- 公共入口 ----------

    def run(
        self, task: str, *, config: RunConfig | None = None, db: Session | None = None, run_id: str | None = None
    ) -> RunResult:
        from app.agent.events import new_run_id

        cfg = (config or RunConfig()).normalized()
        state = new_state(run_id or new_run_id(), self.system_prompt, task)
        state.scratchpad["task"] = task
        sink = self._make_sink(db, state.run_id)
        em = Emitter(state.run_id, sink)
        self._upsert_run(db, state, cfg)
        skill = None
        if cfg.skill:
            try:
                skill = self.skills.get(cfg.skill)
                em.emit(
                    SKILL_ACTIVATED,
                    data={"skill": skill.name, "tools": skill.tools, "description": skill.description[:100]},
                )
            except KeyError as e:
                em.emit(SKILL_ACTIVATED, data={"skipped": True, "reason": str(e)[:100]})
        em.emit(RUN_STARTED, data={"task": task, "agent": self.agent_name, "tools": self._tool_names(cfg)})
        if self.evidence_provider is not None:
            try:
                hits = self.evidence_provider(task)
                if hits:
                    section = "[检索证据（按相关性排序，引用时标注来源）]\n" + "\n".join(
                        f"- ({h.filename}) {h.content[:200]}" for h in hits[:3]
                    )
                    insert_at = sum(1 for m in state.messages if m.get("role") == "system")
                    state.messages.insert(insert_at, {"role": "system", "content": section})
                    em.emit(EVIDENCE_ATTACHED, data={"count": len(hits[:3]), "sources": [h.filename for h in hits[:3]]})
            except Exception as e:  # noqa: BLE001 — 证据预取失败不阻塞 run
                em.emit(EVIDENCE_ATTACHED, data={"error": str(e)[:100]})
        if skill:
            # Skill：工具白名单（与 allowlist 取交集）+ 方法论提示
            if skill.tools:
                cfg.tool_allowlist = (
                    set(skill.tools) if not cfg.tool_allowlist else (set(cfg.tool_allowlist) & set(skill.tools))
                )
            if skill.prompt:
                insert_at = sum(1 for m in state.messages if m.get("role") == "system")
                state.messages.insert(insert_at, {"role": "system", "content": f"[技能：{skill.name}]\n{skill.prompt}"})
        if self.memory is not None:
            recalled = self.memory.recall(task, top_k=3)
            prompt = recall_prompt(recalled)
            if prompt:
                # 记忆紧跟主 system 之后、任务之前——比主指令弱，比检索证据强
                state.messages.insert(1, {"role": "system", "content": prompt})
                em.emit(MEMORY_RECALLED, data={"count": len(recalled), "items": [r.content[:60] for r in recalled]})
        if cfg.plan_first:
            plan = make_plan(self.gateway, task, self._tool_names(cfg), db=db)
            if plan:
                state.scratchpad["plan"] = plan
                section = plan_system_section(plan)
                # 计划段插在 system 主指令与记忆之后
                insert_at = 2 if any(m.get("role") == "system" for m in state.messages[1:2]) else 1
                state.messages.insert(insert_at, {"role": "system", "content": section})
                em.emit(
                    PLAN_CREATED,
                    data={
                        "subtasks": plan["subtasks"],
                        "done_when": plan.get("done_when", ""),
                        "model": plan.get("model"),
                    },
                )
            else:
                em.emit(PLAN_CREATED, data={"skipped": True})
        return self._loop(state, cfg, em, db)

    def resume(
        self,
        run_id: str,
        *,
        approved: bool,
        by: str | None = None,
        db: Session | None = None,
        note: str | None = None,
        config: RunConfig | None = None,
    ) -> RunResult:
        """审批恢复：解决 pending 工具后，继续处理同批剩余工具，再回主循环。

        config 显式传入时优先（API 层从 AgentRun.config 还原）；否则回退读取 run 记录。
        并发保护：DB 场景用 agent_runs.status 的条件更新抢占——
        只有一个 resume 能把 waiting_human 改成 running，输者抛 RuntimeError（API 返回 409）。
        """
        if not self.checkpoint:
            raise RuntimeError("resume requires a checkpoint store")
        state = self.checkpoint.load(run_id)
        if not state:
            raise LookupError(f"no checkpoint for run {run_id}")
        if state.status != STATUS_WAITING_HUMAN or not state.pending_approval:
            raise RuntimeError(f"run {run_id} is not waiting for approval (status={state.status})")

        cfg = config or self._config_from_run(db, run_id)
        if not self._claim_run(db, run_id):
            raise RuntimeError(f"run {run_id} was resumed by another request")
        sink = self._make_sink(db, run_id)
        last_seq = self._last_seq(db, run_id)
        em = Emitter(run_id, sink, start_seq=last_seq)
        em.emit(APPROVAL_RECEIVED, iteration=state.iteration, data={"approved": approved, "by": by, "note": note})

        call = state.pending_approval["tool_call"]
        if approved:
            tool_result = self._execute_tool(state, call, em, cfg, approved=True)
        else:
            tool_result = {"error": f"rejected by human{f': {note}' if note else ''}"}
            self._record_tool_returned(em, state.iteration, call, tool_result, 0, rejected=True)
        state.add_message(
            role="tool", tool_call_id=call["id"], content=json.dumps(tool_result, ensure_ascii=False, default=str)
        )
        state.pending_approval = None
        state.status = STATUS_RUNNING
        # 游标指向 pending 项；它已处理完，下一个是 cursor+1
        state.tool_batch_cursor += 1
        self._save_checkpoint(state, "approval_resolved", em)
        self._upsert_run(db, state, cfg)

        # 同批剩余工具：从游标续跑（老 checkpoint 无批次时跳过，直接回主循环）
        batch = state.tool_batch or []
        if state.tool_batch_cursor < len(batch):
            outcome = self._process_batch(state, batch, cfg, em, db)
            if outcome == "paused":
                return RunResult(state, self._events_of(em))
            if outcome == "fatal":
                return self._finish(state, cfg, em, db)
        return self._loop(state, cfg, em, db)

    # ---------- 主循环 ----------

    def _loop(self, state: AgentState, cfg: RunConfig, em: Emitter, db: Session | None) -> RunResult:
        try:
            while not state.is_terminal:
                # 迭代上限在这里判定（而不是只靠 Guard），保证不调模型也能终止
                if state.iteration >= cfg.max_iterations:
                    state.status = "max_iterations"
                    state.error = f"reached max iterations ({cfg.max_iterations})"
                    break
                state.iteration += 1
                parent = f"iteration:{state.iteration}"
                em.emit(
                    ITERATION_STARTED,
                    iteration=state.iteration,
                    parent="run",
                    data={"message_count": len(state.messages)},
                )

                em.emit(
                    LLM_CALLED,
                    iteration=state.iteration,
                    parent=parent,
                    data={"message_count": len(state.messages), "tools_offered": len(self._tool_names(cfg))},
                )
                # Context Engine：决定本轮模型看到什么
                planner = self._planner_for(cfg)
                if cfg.tool_auto:
                    selection = ToolSelection(
                        strategy="auto", max_tools=cfg.max_tools, task_hint=str(state.scratchpad.get("task", ""))
                    )
                else:
                    strategy = (
                        "allowlist" if cfg.tool_allowlist is not None else ("tags" if cfg.tool_tags else "all")
                    )
                    selection = ToolSelection(strategy=strategy, allow=cfg.tool_allowlist, tags=cfg.tool_tags)
                bundle = planner.assemble(state.messages, self.registry, selection)
                state.context_snapshots[str(state.iteration)] = bundle.summary()
                em.emit(CONTEXT_ASSEMBLED, iteration=state.iteration, parent=parent, data=bundle.summary())
                t0 = time.perf_counter()
                response = self.gateway.chat(
                    bundle.messages,
                    task=cfg.task,
                    temperature=cfg.temperature,
                    tools=bundle.tools,
                    db=db,
                )
                latency = int((time.perf_counter() - t0) * 1000)
                state.usage.add_llm(response.prompt_tokens, response.completion_tokens)
                em.emit(
                    LLM_RESPONDED,
                    iteration=state.iteration,
                    parent=parent,
                    duration_ms=latency,
                    data={
                        "model": response.model,
                        "content": response.content,
                        "tool_calls": response.tool_calls,
                        "finish_reason": response.finish_reason,
                        "usage": {"prompt": response.prompt_tokens, "completion": response.completion_tokens},
                    },
                )

                if not response.tool_calls:
                    state.status = STATUS_COMPLETED
                    state.final_content = response.content
                    state.add_message(role="assistant", content=response.content)
                    break

                state.add_message(
                    role="assistant",
                    content=response.content or None,
                    tool_calls=[
                        {
                            "id": c["id"],
                            "type": "function",
                            "function": {
                                "name": c["name"],
                                "arguments": json.dumps(c["arguments"], ensure_ascii=False),
                            },
                        }
                        for c in response.tool_calls
                    ],
                )
                # 本轮工具批次：审批暂停时整批持久化，恢复后续跑
                state.tool_batch = [dict(c) for c in response.tool_calls]
                state.tool_batch_cursor = 0

                outcome = self._process_batch(state, state.tool_batch, cfg, em, db)
                if outcome == "paused":
                    return RunResult(state, self._events_of(em))
                if outcome == "fatal":
                    break

            if state.status == STATUS_RUNNING:
                state.status = STATUS_COMPLETED if state.final_content else STATUS_BLOCKED
        except (NoModelAvailable, RegistryError):
            # 模型未配置是基础设施问题，不是"任务失败"：标记后向上抛，交给 API 层返回 503/400
            state.status = STATUS_FAILED
            state.error = "no model available"
            self._upsert_run(db, state, cfg)
            raise
        except Exception as e:  # noqa: BLE001 — 其他未预期异常都结束 run，不向上抛
            state.status = STATUS_FAILED
            state.error = f"{type(e).__name__}: {e}"
            em.emit(RUN_FAILED, iteration=state.iteration, data={"error": state.error})
        return self._finish(state, cfg, em, db)

    # ---------- 工具批次 ----------

    def _process_batch(
        self, state: AgentState, calls: list[dict], cfg: RunConfig, em: Emitter, db: Session | None
    ) -> str:
        """处理一轮 tool_calls（从 state.tool_batch_cursor 起）。返回 done / fatal / paused。

        不变量：每个 assistant.tool_call_id 最终都有对应 tool 消息——
        遇到需审批工具时先推进游标到该项、持久化整批再暂停，恢复后从这里续跑。
        """
        parent = f"iteration:{state.iteration}"
        for i in range(state.tool_batch_cursor, len(calls)):
            state.tool_batch_cursor = i
            call = calls[i]
            verdict = self.guards.check(state, call)
            em.emit(
                GUARD_CHECKED,
                iteration=state.iteration,
                parent=parent,
                data={
                    "tool": call["name"],
                    "allowed": verdict.allowed,
                    "fatal": verdict.fatal,
                    "reason": verdict.reason,
                    "guard": verdict.guard,
                    "cached": verdict.cached_result is not None,
                },
            )
            if not verdict.allowed and verdict.fatal:
                state.status = verdict.status or STATUS_BLOCKED
                state.error = verdict.reason
                return "fatal"
            if not verdict.allowed:
                tool_result = {"error": verdict.reason}
                self._record_tool_returned(em, state.iteration, call, tool_result, 0, blocked=True)
            elif verdict.cached_result is not None:
                tool_result = verdict.cached_result
                self._record_tool_returned(em, state.iteration, call, tool_result, 0, cached=True)
            else:
                tool = self.registry.find(call["name"])  # 不抛；未知工具走 _execute_tool 的 UnknownTool 分支
                if tool is not None and tool.requires_approval:
                    state.pending_approval = {"tool_call": call}
                    state.status = STATUS_WAITING_HUMAN
                    em.emit(
                        APPROVAL_REQUESTED,
                        iteration=state.iteration,
                        parent=parent,
                        data={
                            "tool": call["name"],
                            "arguments": call["arguments"],
                            "tool_call_id": call["id"],
                            "batch_size": len(calls),
                            "batch_index": i,
                        },
                    )
                    self._save_checkpoint(state, "approval", em)
                    self._upsert_run(db, state, cfg)
                    return "paused"
                tool_result = self._execute_tool(state, call, em, cfg)
            state.add_message(
                role="tool",
                tool_call_id=call["id"],
                content=json.dumps(tool_result, ensure_ascii=False, default=str),
            )
            state.tool_batch_cursor = i + 1
            self._save_checkpoint(state, "tool_end", em)
        state.tool_batch = None
        state.tool_batch_cursor = 0
        return "done"

    def _finish(self, state: AgentState, cfg: RunConfig, em: Emitter, db: Session | None) -> RunResult:
        """run 收尾：终态事件 + 最终落库。_loop 正常/异常结束、resume 批次 fatal 共用。"""
        self._upsert_run(db, state, cfg)
        if state.status == STATUS_COMPLETED:
            em.emit(
                RUN_COMPLETED,
                iteration=state.iteration,
                data={
                    "final_content": state.final_content,
                    "iterations": state.iteration,
                    "usage": state.usage.__dict__,
                },
            )
        elif state.status not in (STATUS_WAITING_HUMAN, STATUS_FAILED):
            em.emit(RUN_FAILED, iteration=state.iteration, data={"error": state.error, "status": state.status})
        self._save_checkpoint(state, "run_end", em)
        return RunResult(state, self._events_of(em))

    # ---------- 工具执行 ----------

    def _execute_tool(
        self, state: AgentState, call: ToolCall, em: Emitter, cfg: RunConfig, *, approved: bool = False
    ) -> dict[str, Any]:
        iteration = state.iteration
        parent = f"iteration:{iteration}"
        em.emit(
            TOOL_CALLED,
            iteration=iteration,
            parent=parent,
            data={
                "tool": call["name"],
                "arguments": call["arguments"],
                "tool_call_id": call["id"],
                "approved": approved,
            },
        )
        t0 = time.perf_counter()
        try:
            tool = self.registry.get(call["name"])
            raw = tool.invoke(call["arguments"])
            result: dict[str, Any] = {"ok": True, "result": self._jsonable(raw)}
        except UnknownTool as e:
            result = {"error": str(e)}
        except Exception as e:  # noqa: BLE001 — 工具错误是结果，不是终止
            result = {"error": f"{type(e).__name__}: {e}"}
        latency = int((time.perf_counter() - t0) * 1000)

        if "error" in result:
            state.usage.tool_errors += 1
        elif cfg.idempotency and (tool.idempotent or approved):
            # 幂等记录：天然幂等工具，以及人工审批过的工具（副作用动作，run 内不得重复执行）。
            # 注意 at-least-once：进程在"已执行未落盘"窗口崩溃时，恢复后可能再执行一次。
            from app.agent.tools import canonical_key

            state.executed[canonical_key(call["name"], call["arguments"])] = result
        state.usage.tool_calls += 1
        self._record_tool_returned(em, iteration, call, result, latency)
        return result

    def _record_tool_returned(
        self,
        em: Emitter,
        iteration: int,
        call: ToolCall,
        result: dict[str, Any],
        latency_ms: int,
        *,
        cached: bool = False,
        blocked: bool = False,
        rejected: bool = False,
    ) -> None:
        em.emit(
            TOOL_RETURNED,
            iteration=iteration,
            parent=f"iteration:{iteration}",
            duration_ms=latency_ms,
            data={
                "tool": call["name"],
                "tool_call_id": call["id"],
                "result": result,
                "is_error": "error" in result,
                "cached": cached,
                "blocked": blocked,
                "rejected": rejected,
            },
        )

    # ---------- 持久化辅助 ----------

    def _save_checkpoint(self, state: AgentState, reason: str, em: Emitter) -> None:
        if self.checkpoint:
            self.checkpoint.save(state, reason)
            em.emit(CHECKPOINT_SAVED, iteration=state.iteration, data={"reason": reason, "status": state.status})

    def _upsert_run(self, db: Session | None, state: AgentState, cfg: RunConfig) -> None:
        if db is None:
            return
        row = db.query(AgentRun).filter(AgentRun.run_id == state.run_id).first()
        if not row:
            row = AgentRun(run_id=state.run_id, task=state.messages[-1]["content"] if state.messages else "")
            db.add(row)
        row.agent_name = self.agent_name
        row.status = state.status
        row.iteration = state.iteration
        row.final_content = state.final_content
        row.error = state.error
        row.usage = state.usage.__dict__
        row.config = cfg.to_persist()
        db.commit()

    def _claim_run(self, db: Session | None, run_id: str) -> bool:
        """并发恢复抢占：condition update，只有一个请求能把 waiting_human 抢成 running。"""
        if db is None:
            return True
        updated = (
            db.query(AgentRun)
            .filter(AgentRun.run_id == run_id, AgentRun.status == STATUS_WAITING_HUMAN)
            .update({AgentRun.status: STATUS_RUNNING}, synchronize_session=False)
        )
        db.commit()
        return bool(updated)

    def _make_sink(self, db: Session | None, run_id: str) -> EventSink:
        sinks: list[EventSink] = [self._sink] if self._sink is not None else [InMemorySink()]
        if db is not None:
            sinks.append(DBEventSink(db))
        return CompositeSink(*sinks)

    def _events_of(self, em: Emitter) -> list[dict[str, Any]]:
        # CompositeSink 的第一个是 InMemory
        first = em.sink.sinks[0] if isinstance(em.sink, CompositeSink) else em.sink
        return [e.to_dict() for e in first.events] if isinstance(first, InMemorySink) else []

    def _config_from_run(self, db: Session | None, run_id: str) -> RunConfig:
        if db is not None:
            row = db.query(AgentRun).filter(AgentRun.run_id == run_id).first()
            if row and row.config:
                return RunConfig.from_persist(row.config)
        return RunConfig()

    def _last_seq(self, db: Session | None, run_id: str) -> int:
        from app.agent.checkpoint import AgentEvent

        if db is None:
            return 0
        row = db.query(AgentEvent.seq).filter(AgentEvent.run_id == run_id).order_by(AgentEvent.seq.desc()).first()
        return row[0] if row else 0

    def _tool_names(self, cfg: RunConfig) -> list[str]:
        names = self.registry.names()
        return sorted(cfg.tool_allowlist) if cfg.tool_allowlist is not None else names

    def _planner_for(self, cfg: RunConfig) -> ContextPlanner:
        """按 run 配置构造 planner。预算来自 cfg；压缩参数用默认。"""
        return ContextPlanner(budget=TokenBudget(total=cfg.context_budget), keep_recent=cfg.keep_recent)

    @staticmethod
    def _jsonable(v: Any) -> Any:
        try:
            json.dumps(v)
            return v
        except TypeError:
            return str(v)


class DBEventSink:
    def __init__(self, db: Session) -> None:
        self.db = db

    def on_event(self, event) -> None:
        from app.agent.checkpoint import AgentEvent

        self.db.add(
            AgentEvent(
                run_id=event.run_id,
                seq=event.seq,
                type=event.type,
                iteration=event.iteration,
                parent=event.parent,
                data=event.data,
                duration_ms=event.duration_ms,
                ts=datetime.fromisoformat(event.ts),
            )
        )
        self.db.commit()
