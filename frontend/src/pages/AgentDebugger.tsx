/**
 * Agent Debugger（Observability 工作台）
 *
 * 三个视图：
 * 1. Runs 列表：状态筛选、usage 概览、点击进入详情
 * 2. Run 详情：任务/配置/最终答案 + 事件时间线（按迭代分组）
 * 3. Inspector：某轮迭代的上下文组成（Context Engine 的 sections）
 *    与 Checkpoint 回放（模型当时收到的完整 messages）
 */

import {
  ArrowRightOutlined,
  BugOutlined,
  CheckCircleOutlined,
  ClockCircleOutlined,
  ReloadOutlined,
  RollbackOutlined,
  StopOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from '@ant-design/icons'
import {
  Alert,
  Badge,
  Button,
  Card,
  Descriptions,
  Drawer,
  Empty,
  Modal,
  Segmented,
  Space,
  Statistic,
  Table,
  Tag,
  Timeline,
  Tooltip,
  Typography,
  Input,
} from 'antd'
import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { agentApi } from '../api/client'
import { useT } from '../i18n'
import { useLocaleStore } from '../i18n/locale'
import { zh as zhDict } from '../i18n/zh'
import { en as enDict } from '../i18n/en'
import { errorText } from '../api/client'
import type { AgentEvent, AgentRun, AgentRunStatus, CheckpointInfo, ContextSnapshot, RunStateSnapshot } from '../types'

const STATUS_COLOR: Record<AgentRunStatus, string> = {
  running: 'blue',
  waiting_human: 'orange',
  completed: 'green',
  failed: 'red',
  max_iterations: 'volcano',
  budget_exceeded: 'volcano',
  blocked: 'default',
}

const EVENT_ICON: Record<string, ReactNode> = {
  run_started: <ThunderboltOutlined />,
  iteration_started: <ReloadOutlined />,
  context_assembled: <BugOutlined />,
  llm_responded: <ClockCircleOutlined />,
  guard_checked: <StopOutlined />,
  approval_requested: <UserOutlined />,
  approval_received: <UserOutlined />,
  tool_returned: <ArrowRightOutlined />,
  checkpoint_saved: <RollbackOutlined />,
  run_completed: <CheckCircleOutlined />,
  run_failed: <StopOutlined />,
}

function tr(key: string, params?: Record<string, string | number>) {
  const locale = useLocaleStore.getState().locale
  const text = ((locale === 'en' ? enDict : zhDict) as Record<string, string>)[key] ?? (zhDict as Record<string, string>)[key] ?? key
  if (!params) return text as string
  return (text as string).replace(/\{(\w+)\}/g, (_, n) => String(params[n] ?? `{${n}}`))
}

function eventDesc(e: AgentEvent): string {
  const d = e.data as Record<string, unknown>
  switch (e.type) {
    case 'run_started':
      return `${tr('dbg.ev.task')}：${String(d.task ?? '').slice(0, 80)}`
    case 'iteration_started':
      return `${tr('dbg.ev.messages')} ${d.message_count ?? '—'}`
    case 'context_assembled': {
      const names = (d.tool_names as string[] | undefined) ?? []
      return `${d.total_tokens ?? '—'} tok / ${d.message_count ?? '—'} 消息 / 工具 ${names.join(', ') || '—'}${d.within_budget ? '' : '（超预算）'}`
    }
    case 'llm_responded':
      return `${d.model ?? ''} · ${(d.usage as {prompt?: number; completion?: number} | undefined)?.prompt ?? '—'}+${(d.usage as {completion?: number} | undefined)?.completion ?? '—'} tok${d.tool_calls && (d.tool_calls as unknown[]).length ? ` · ${(d.tool_calls as unknown[]).length} 个工具调用` : ' · 最终回答'}`
    case 'guard_checked': {
      const label = d.allowed ? (d.cached ? tr('dbg.ev.idempotent') : tr('dbg.ev.pass')) : d.fatal ? tr('dbg.ev.hardBlock') : tr('dbg.ev.softBlock')
      return `${d.tool ?? ''}: ${label}${d.reason ? ` — ${String(d.reason).slice(0, 60)}` : ''}`
    }
    case 'approval_requested':
      return `${d.tool ?? ''} ${JSON.stringify(d.arguments ?? {}).slice(0, 80)}${d.batch_size != null ? `（${tr('dbg.ev.batch')} ${Number(d.batch_index ?? 0) + 1}/${d.batch_size}，${tr('dbg.ev.batchResume')}）` : ''}`
    case 'approval_received':
      return `${d.approved ? tr('dbg.ev.approved') : tr('dbg.ev.rejected')} by ${d.by ?? '—'}`
    case 'tool_called':
      return `${d.tool ?? ''} ${JSON.stringify(d.arguments ?? {}).slice(0, 70)}`
    case 'tool_returned': {
      const isErr = d.is_error ? '❌ ' : d.cached ? '⚡ ' : d.rejected ? '🚫 ' : ''
      let extra = ''
      const r = d.result as Record<string, unknown> | undefined
      if (!d.is_error && d.tool === 'search_graph' && r) {
        // 图谱检索：显示实体/关系/截断摘要（V0.8）
        const ents = (r.entities as unknown[] | undefined)?.length ?? 0
        const rels = (r.relations as unknown[] | undefined)?.length ?? 0
        const truncMap = r.truncated as Record<string, number> | undefined
        const truncated = truncMap ? Object.values(truncMap).some((v) => v > 0) : false
        extra = ` · ${tr('dbg.ev.entities')} ${ents} / ${tr('dbg.ev.relations')} ${rels}${truncated ? tr('dbg.ev.truncated') : ''}`
      }
      if (!d.is_error && d.tool === 'search_knowledge' && r) {
        extra = ` · ${tr('dbg.ev.hits')} ${r.hit_count ?? '—'}`
      }
      return `${d.tool ?? ''}: ${isErr}${JSON.stringify(d.result ?? {}).slice(0, 90)}${extra}`
    }
    case 'checkpoint_saved':
      return `${tr('dbg.ev.reason')} ${d.reason ?? ''} · ${tr('dbg.ev.status')} ${d.status ?? ''}`
    case 'run_completed':
      return `${tr('dbg.ev.iterations')} ${d.iterations ?? '—'} · ${JSON.stringify(d.usage ?? {}).slice(0, 60)}`
    case 'run_failed':
      return String(d.error ?? d.status ?? '')
    default:
      return JSON.stringify(d).slice(0, 80)
  }
}

const TOOL_TONES = new Set(['tool_called', 'tool_returned'])
const RISK_TONES = new Set(['guard_checked', 'approval_requested', 'run_failed'])

function eventColor(e: AgentEvent): string {
  if (e.type === 'run_completed') return 'green'
  if (e.type === 'run_failed') return 'red'
  if (e.type === 'approval_requested') return 'orange'
  if (RISK_TONES.has(e.type)) return 'gray'
  if (TOOL_TONES.has(e.type)) return 'blue'
  return 'gray'
}

export default function AgentDebugger() {
  const { t } = useT()
  const [statusFilter, setStatusFilter] = useState<string | undefined>()
  const [runs, setRuns] = useState<AgentRun[]>([])
  const [selected, setSelected] = useState<AgentRun | null>(null)
  const [events, setEvents] = useState<AgentEvent[]>([])
  const [checkpoints, setCheckpoints] = useState<CheckpointInfo[]>([])
  const [contextIter, setContextIter] = useState<number | null>(null)
  const [context, setContext] = useState<ContextSnapshot | null>(null)
  const [checkpointState, setCheckpointState] = useState<{ iteration: number; state: RunStateSnapshot } | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [resumeOpen, setResumeOpen] = useState(false)
  const [rerunOpen, setRerunOpen] = useState(false)
  const [liveTask, setLiveTask] = useState('分析 A 企业的经营风险')
  const [liveEvents, setLiveEvents] = useState<{ type: string; data: Record<string, unknown> }[]>([])
  const [liveRunning, setLiveRunning] = useState(false)

  const loadRuns = useCallback(async () => {
    try {
      setRuns((await agentApi.runs(statusFilter)).runs)
    } catch (e) {
      setError(errorText(e))
    }
  }, [statusFilter])

  useEffect(() => {
    loadRuns()
  }, [loadRuns])

  const openRun = useCallback(async (run: AgentRun) => {
    setSelected(run)
    setEvents([])
    setCheckpoints([])
    setContext(null)
    setCheckpointState(null)
    setLoading(true)
    try {
      const [ev, cp] = await Promise.all([agentApi.events(run.run_id), agentApi.checkpoints(run.run_id)])
      setEvents(ev.events)
      setCheckpoints(cp.checkpoints)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
  }, [])

  const iterations = useMemo(() => {
    const map = new Map<number, AgentEvent[]>()
    for (const e of events) {
      const key = e.iteration ?? 0
      if (!map.has(key)) map.set(key, [])
      map.get(key)!.push(e)
    }
    return [...map.entries()].sort((a, b) => a[0] - b[0])
  }, [events])

  const showContext = useCallback(async (iteration: number) => {
    if (!selected) return
    setLoading(true)
    try {
      setContext((await agentApi.context(selected.run_id, iteration)).context)
      setContextIter(iteration)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
  }, [selected])

  const showCheckpoint = useCallback(async (iteration: number) => {
    if (!selected) return
    setLoading(true)
    try {
      const cp = await agentApi.checkpoint(selected.run_id, iteration)
      setCheckpointState({ iteration, state: cp.state })
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
  }, [selected])

  const liveRun = useCallback(
    async (task: string) => {
      setLiveEvents([])
      setLiveRunning(true)
      setError(null)
      try {
        const resp = await fetch('/api/agent/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ task }),
        })
        if (!resp.ok || !resp.body) throw new Error(`SSE HTTP ${resp.status}`)
        const reader = resp.body.getReader()
        const dec = new TextDecoder()
        let buf = ''
        for (;;) {
          const { done, value } = await reader.read()
          if (done) break
          buf += dec.decode(value, { stream: true })
          const blocks = buf.split('\n\n')
          buf = blocks.pop() ?? ''
          for (const block of blocks) {
            const lines = block.split('\n')
            const etype = lines.find((l) => l.startsWith('event: '))?.slice(7)
            const dataLine = lines.find((l) => l.startsWith('data: '))?.slice(6)
            if (!etype) continue
            const data = dataLine ? (JSON.parse(dataLine) as Record<string, unknown>) : {}
            if (etype === 'run_final') {
              await loadRuns()
            } else if (etype !== 'open') {
              setLiveEvents((prev) => [...prev, { type: etype, data }])
            }
          }
        }
      } catch (e) {
        setError(errorText(e))
      } finally {
        setLiveRunning(false)
      }
    },
    [loadRuns],
  )

  const rerun = useCallback(
    async (task: string, maxIterations: number, tokenBudget: number) => {
      if (!selected) return
      setLoading(true)
      setError(null)
      try {
        const r = await agentApi.runTask({ task, max_iterations: maxIterations, token_budget: tokenBudget })
        await loadRuns()
        const fresh = await agentApi.run(r.run_id)
        await openRun(fresh)
        setRerunOpen(false)
      } catch (e) {
        setError(errorText(e))
      } finally {
        setLoading(false)
      }
    },
    [selected, loadRuns, openRun],
  )

  const resume = useCallback(async (approved: boolean) => {
    if (!selected) return
    setLoading(true)
    try {
      await agentApi.resume(selected.run_id, approved, 'debugger')
      const fresh = await agentApi.run(selected.run_id)
      setSelected(fresh)
      await Promise.all([openRun(fresh), loadRuns()])
      setResumeOpen(false)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
  }, [selected, openRun, loadRuns])

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        Agent Debugger
      </Typography.Title>
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}

      {/* ---- 实时执行（SSE） ---- */}
      <Card title={t('dbg.live')}>
        <Space orientation="vertical" size={8} style={{ width: '100%' }}>
          <Space wrap>
            <Input style={{ width: 420 }} value={liveTask} onChange={(ev: unknown) => setLiveTask((ev as { target: { value: string } }).target.value)} placeholder="输入任务" />
            <Button
              type="primary"
              loading={liveRunning}
              onClick={() => liveRun(liveTask)}
            >
              {t('dbg.liveRun')}
            </Button>
          </Space>
          {liveEvents.length > 0 && (
            <div style={{ maxHeight: 260, overflow: 'auto', width: '100%' }}>
              <Timeline
                items={liveEvents.map((e, i) => ({
                  key: i,
                  color: eventColor({ type: e.type } as AgentEvent),
                  children: (
                    <span>
                      <Tag style={{ marginRight: 8 }}>{e.type}</Tag>
                      <span style={{ fontSize: 12 }}>{String(JSON.stringify(e.data)).slice(0, 120)}</span>
                    </span>
                  ),
                }))}
              />
            </div>
          )}
        </Space>
      </Card>

      {/* ---- Runs 列表 ---- */}
      <Card
        title={t('dbg.records')}
        extra={
          <Space>
            <Segmented
              value={statusFilter ?? 'all'}
              onChange={(v) => setStatusFilter(v === 'all' ? undefined : (v as string))}
              options={[
                { value: 'all', label: t('dbg.allStatuses') },
                { value: 'waiting_human', label: t('dbg.waitingApproval') },
                { value: 'completed', label: t('dbg.completed') },
                { value: 'failed', label: t('dbg.failed') },
              ]}
            />
            <Button icon={<ReloadOutlined />} onClick={loadRuns}>
              {t('common.refresh')}
            </Button>
          </Space>
        }
      >
        <Table
          rowKey="run_id"
          size="small"
          pagination={{ pageSize: 10 }}
          dataSource={runs}
          onRow={(r) => ({ onClick: () => openRun(r), style: { cursor: 'pointer' } })}
          columns={[
            { title: 'Run', dataIndex: 'run_id', width: 130, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
            { title: t('llm.task'), dataIndex: 'task', ellipsis: true },
            {
              title: t('kh.col.status'),
              dataIndex: 'status',
              width: 120,
              render: (s: AgentRunStatus) => <Badge color={STATUS_COLOR[s] ?? 'default'} text={s} />,
            },
            { title: t('dbg.iterations'), dataIndex: 'iteration', width: 70 },
            {
              title: 'Token',
              width: 110,
              render: (_: unknown, r: AgentRun) => `${r.usage?.prompt_tokens ?? 0}+${r.usage?.completion_tokens ?? 0}`,
            },
            {
              title: t('dbg.tools'),
              width: 90,
              render: (_: unknown, r: AgentRun) =>
                r.usage ? `${r.usage.tool_calls} ${t('dbg.ev.calls')}${r.usage.tool_errors ? ` / ${r.usage.tool_errors} ${t('dbg.errors')}` : ''}` : '—',
            },
            { title: t('dbg.updatedAt'), dataIndex: 'updated_at', width: 170, render: (v: string | null) => v?.replace('T', ' ') ?? '—' },
          ]}
          locale={{ emptyText: <Empty description="No agent runs yet" /> }}
        />
      </Card>

      {/* ---- Run 详情 ---- */}
      {selected && (
        <Card
          title={
            <Space>
              <Typography.Text code>{selected.run_id}</Typography.Text>
              <Badge color={STATUS_COLOR[selected.status] ?? 'default'} text={selected.status} />
            </Space>
          }
          extra={
            <Space>
              <Button onClick={() => setRerunOpen(true)}>{t('dbg.rerun')}</Button>
              {selected.status === 'waiting_human' && (
                <Button type="primary" danger onClick={() => setResumeOpen(true)}>
                  {t('dbg.approveOrResume')}
                </Button>
              )}
            </Space>
          }
        >
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ margin: 0 }}>{selected.task}</Typography.Paragraph>
            {selected.final_content && (
              <Card size="small" type="inner" title={t('dbg.finalAnswer')}>
                <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{selected.final_content}</Typography.Paragraph>
              </Card>
            )}
            {selected.error && <Alert type="error" showIcon message={selected.error} />}
            <Space size={32} wrap>
              <Statistic title={t('dbg.iterations')} value={selected.iteration} />
              <Statistic title={t('dbg.llmCalls')} value={selected.usage?.llm_calls ?? 0} />
              <Statistic title={t('dbg.toolCalls')} value={selected.usage?.tool_calls ?? 0} suffix={selected.usage?.tool_errors ? `/${selected.usage.tool_errors} 错` : ''} />
              <Statistic title="Token" value={selected.usage ? (selected.usage.prompt_tokens ?? 0) + (selected.usage.completion_tokens ?? 0) : 0} />
            </Space>
            <Descriptions
              size="small"
              column={3}
              items={[
                { key: 'mi', label: t('dbg.maxIter'), children: selected.config?.max_iterations ?? '—' },
                { key: 'bud', label: t('dbg.tokenBudget'), children: selected.config?.token_budget ?? '—' },
                {
                  key: 'allow',
                  label: t('dbg.toolAllowlist'),
                  children: selected.config?.tool_allowlist?.length ? selected.config.tool_allowlist.join(', ') : t('dbg.all'),
                },
              ]}
            />
          </Space>
        </Card>
      )}

      {/* ---- 事件时间线 ---- */}
      {selected && (
        <Card title={t('dbg.timeline')} loading={loading}>
          {iterations.length === 0 ? (
            <Empty description={t('dbg.noEvents')} />
          ) : (
            <Timeline
              items={iterations.flatMap(([iter, evs]) => [
                {
                  color: 'blue',
                  children: (
                    <Space size={8}>
                      <Typography.Text strong>{t('dbg.iterLabel', { n: iter })}</Typography.Text>
                      {iter > 0 && (
                        <>
                          <Button size="small" type="link" icon={<BugOutlined />} onClick={() => showContext(iter)}>
                            {t('dbg.context')}
                          </Button>
                          {checkpoints.some((c) => c.iteration === iter) && (
                            <Button size="small" type="link" icon={<RollbackOutlined />} onClick={() => showCheckpoint(iter)}>
                              {t('dbg.replay')}
                            </Button>
                          )}
                        </>
                      )}
                    </Space>
                  ),
                },
                ...evs.map((e) => ({
                  color: eventColor(e),
                  dot: EVENT_ICON[e.type],
                  children: (
                    <span>
                      <Tag style={{ marginRight: 8 }}>{e.type}</Tag>
                      <span>{eventDesc(e)}</span>
                      {e.duration_ms != null && e.duration_ms > 0 && (
                        <Tooltip title={t('rag.latency')}>
                          <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
                            {e.duration_ms}ms
                          </Typography.Text>
                        </Tooltip>
                      )}
                    </span>
                  ),
                })),
              ])}
            />
          )}
        </Card>
      )}

      {/* ---- Context Inspector 抽屉 ---- */}
      <Drawer
        title={contextIter != null ? t('dbg.ctxTitle', { n: contextIter }) : t('dbg.context')}
        open={context != null}
        onClose={() => setContext(null)}
        width={560}
      >
        {context && (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Space size={24}>
              <Statistic title={t('dbg.totalTokens')} value={context.total_tokens} />
              <Statistic
                title={t('dbg.withinBudget')}
                value={context.within_budget ? t('dbg.yes') : t('dbg.no')}
                valueStyle={{ color: context.within_budget ? '#3f8600' : '#cf1322' }}
              />
              <Statistic title={t('dbg.msgTools')} value={`${context.message_count} / ${context.tool_count}`} />
            </Space>
            <div>
              <Typography.Text type="secondary">{t('dbg.providedTools')}：</Typography.Text>
              <div style={{ marginTop: 4 }}>
                {context.tool_names.map((t) => (
                  <Tag key={t}>{t}</Tag>
                ))}
              </div>
            </div>
            <Table
              rowKey="name"
              size="small"
              pagination={false}
              dataSource={context.sections}
              columns={[
                { title: t('dbg.col.section'), dataIndex: 'name' },
                { title: 'Token', dataIndex: 'tokens', width: 80 },
                { title: t('dbg.col.count'), dataIndex: 'count', width: 70 },
                {
                  title: t('dbg.col.processed'),
                  dataIndex: 'action',
                  width: 100,
                  render: (a: string) => (
                    <Tag color={a === 'kept' ? 'green' : a === 'dropped' ? 'red' : 'orange'}>{a}</Tag>
                  ),
                },
              ]}
            />
            <Alert
              type="info"
              showIcon
              message={t('dbg.ctxNote')}
            />
          </Space>
        )}
      </Drawer>

      {/* ---- Checkpoint 回放抽屉 ---- */}
      <Drawer
        title={checkpointState ? t('dbg.ckptTitle', { n: checkpointState.iteration }) : t('dbg.replay')}
        open={checkpointState != null}
        onClose={() => setCheckpointState(null)}
        width={640}
      >
        {checkpointState && (
          <Space orientation="vertical" size={8} style={{ width: '100%' }}>
            <Typography.Text type="secondary">
              {t('dbg.ckptNote')}
            </Typography.Text>
            {checkpointState.state.messages.map((m, i) => (
              <Card key={i} size="small" type="inner" title={<Tag>{m.role}</Tag>}>
                <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0, maxHeight: 200, overflow: 'auto' }}>
                  {m.content ?? '(tool_calls)'}
                </Typography.Paragraph>
              </Card>
            ))}
          </Space>
        )}
      </Drawer>

      {/* ---- 审批对话框 ---- */}
      <Modal
        title={t('dbg.hitlTitle')}
        open={resumeOpen}
        onCancel={() => setResumeOpen(false)}
        footer={null}
      >
        {selected?.status === 'waiting_human' && (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Typography.Text>{t('dbg.hitlWaiting')}</Typography.Text>
            <Button type="primary" block loading={loading} onClick={() => resume(true)}>
              {t('dbg.approveResume')}
            </Button>
            <Button danger block loading={loading} onClick={() => resume(false)}>
              {t('dbg.rejectHint')}
            </Button>
          </Space>
        )}
      </Modal>

      {/* ---- 回归重跑对话框 ---- */}
      <Modal title={t('dbg.rerunTitle')} open={rerunOpen} onCancel={() => setRerunOpen(false)} footer={null}>
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Typography.Text type="secondary">
            {t('dbg.rerunNote')}
          </Typography.Text>
          <Button
            type="primary"
            block
            loading={loading}
            onClick={() => selected && rerun(selected.task, selected.config?.max_iterations ?? 10, selected.config?.token_budget ?? 50000)}
          >
            {t('eval.run')}
          </Button>
        </Space>
      </Modal>
    </Space>
  )
}
