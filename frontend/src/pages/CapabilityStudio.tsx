/**
 * 能力图（Capability Studio）：能力图谱可视化 + 自然语言编排。
 *
 * 左列：能力图谱（GraphCanvas）→ 计划预览 → 执行结果；
 * 右列：SettingsSideCard 自然语言编排（解析 → 补齐参数 → 计划干跑 / 执行）。
 * 能力节点按 domain 分轨道着色（ontology: 前缀 = 本体轨道，其余 = 代码轨道）。
 */

import { ClusterOutlined, PlayCircleOutlined, ThunderboltOutlined } from '@ant-design/icons'
import {
  Alert,
  Button,
  Card,
  Empty,
  Input,
  Select,
  Space,
  Tag,
  Timeline,
  Typography,
  theme,
} from 'antd'
import { App as AntApp } from 'antd'
import { useCallback, useEffect, useMemo, useState } from 'react'

import {
  capabilityApi,
  errorText,
  ontologyApi,
  type CapabilityGraph,
  type CapabilityPlanResult,
  type CapabilityResolveResult,
  type CapabilityRunResult,
} from '../api/client'
import GraphCanvas from '../components/GraphCanvas'
import PageHeader from '../components/PageHeader'
import SettingsSideCard from '../components/SettingsSideCard'
import { GraphLegendCard } from '../components/EntityTag'
import { useT } from '../i18n'
import type { GraphData } from '../api/client'
import type { OntologyInfo, OntologyVersion } from '../types'

export default function CapabilityStudio() {
  const { message } = AntApp.useApp()
  const { t } = useT()
  const { token } = theme.useToken()

  const [ontologies, setOntologies] = useState<OntologyInfo[]>([])
  const [versions, setVersions] = useState<OntologyVersion[]>([])
  const [versionId, setVersionId] = useState<number | null>(null)
  const [graph, setGraph] = useState<CapabilityGraph | null>(null)
  const [graphLoading, setGraphLoading] = useState(false)

  const [nlVersionId, setNlVersionId] = useState<number | null>(null)
  const [nlText, setNlText] = useState('')
  const [resolving, setResolving] = useState(false)
  const [resolveResult, setResolveResult] = useState<CapabilityResolveResult | null>(null)
  const [factDrafts, setFactDrafts] = useState<Record<string, string>>({})

  const [plan, setPlan] = useState<CapabilityPlanResult | null>(null)
  const [planning, setPlanning] = useState(false)
  const [run, setRun] = useState<CapabilityRunResult | null>(null)
  const [running, setRunning] = useState(false)

  const loadOntologies = useCallback(async () => {
    try {
      const { ontologies: list } = await ontologyApi.ontologies()
      setOntologies(list)
    } catch (e) {
      message.error(errorText(e))
    }
  }, [message])

  const loadVersions = useCallback(
    async (ontologyId: number) => {
      try {
        const { versions: list } = await ontologyApi.versions(ontologyId)
        setVersions(list)
        const published = list.find((v) => v.status === 'published')
        if (published) setVersionId(published.id)
      } catch (e) {
        message.error(errorText(e))
      }
    },
    [message],
  )

  const loadGraph = useCallback(
    async (vid: number | null) => {
      setGraphLoading(true)
      try {
        setGraph(await capabilityApi.graph(vid))
      } catch (e) {
        message.error(errorText(e))
        setGraph(null)
      } finally {
        setGraphLoading(false)
      }
    },
    [message],
  )

  useEffect(() => {
    void loadOntologies()
  }, [loadOntologies])

  // 挂载即拉全局图（示例领域 Finance/SupplyChain 无需绑定本体）；选版本后叠加本体轨能力
  useEffect(() => {
    void loadGraph(versionId)
  }, [versionId, loadGraph])

  // ---- 能力图 → GraphCanvas 数据（本体轨道 / 代码轨道） ----
  const graphData: GraphData | null = useMemo(() => {
    if (!graph) return null
    const nodes = graph.nodes.map((n) => ({
      id: n.name,
      labels: [n.output || n.name],
      entity_type: n.domain.startsWith('ontology:') ? 'ontology' : 'code',
      description: `inputs: ${n.inputs.join(', ') || '—'} → ${n.output || n.name}`,
      degree: 4,
    }))
    const edges = graph.hierarchy.map((h) => ({
      id: `h:${h.child}:${h.parent}`,
      source: h.child,
      target: h.parent,
      description: null,
      keywords: null,
      weight: 1,
    }))
    return { nodes, edges, is_truncated: false }
  }, [graph])

  const trackCounts = useMemo(() => {
    const counts: Record<string, number> = { ontology: 0, code: 0 }
    if (graph) for (const n of graph.nodes) counts[n.domain.startsWith('ontology:') ? 'ontology' : 'code'] += 1
    return counts
  }, [graph])

  // ---- 自然语言解析 ----
  const doResolve = async () => {
    const text = nlText.trim()
    if (!text) return
    setResolving(true)
    try {
      const r = await capabilityApi.resolve({ text, ontology_version_id: nlVersionId ?? undefined })
      setResolveResult(r)
      const drafts: Record<string, string> = {}
      for (const [port, f] of Object.entries(r.facts)) drafts[port] = JSON.stringify(f.value)
      setFactDrafts(drafts)
      setPlan(null)
      setRun(null)
      message.success(t('cap.nl.parsed'))
    } catch (e) {
      message.error(errorText(e))
    } finally {
      setResolving(false)
    }
  }

  /** 把参数草稿解析回 JSON；失败返回 null 并提示 */
  const parseFacts = (): Record<string, unknown> | null => {
    const facts: Record<string, unknown> = {}
    for (const [port, raw] of Object.entries(factDrafts)) {
      try {
        facts[port] = JSON.parse(raw)
      } catch {
        message.warning(`${port}: ${errorText(new SyntaxError('invalid JSON'))}`)
        return null
      }
    }
    return facts
  }

  // ---- 计划干跑 ----
  const doPlan = async () => {
    if (!resolveResult) return
    const goal = resolveResult.goal
    setPlanning(true)
    try {
      setPlan(await capabilityApi.plan({ goal, facts: Object.keys(factDrafts), ontology_version_id: nlVersionId ?? undefined }))
      message.success(t('cap.plan.done'))
    } catch (e) {
      message.error(errorText(e))
    } finally {
      setPlanning(false)
    }
  }

  // ---- 执行 ----
  const doRun = async () => {
    if (!resolveResult) return
    const facts = parseFacts()
    if (!facts) return
    setRunning(true)
    try {
      setRun(
        await capabilityApi.run({
          goal: resolveResult.goal,
          facts,
          ontology_version_id: nlVersionId ?? undefined,
        }),
      )
      message.success(t('cap.run.done'))
    } catch (e) {
      message.error(errorText(e))
    } finally {
      setRunning(false)
    }
  }

  const sourceTag = (source: CapabilityPlanResult['source']) => {
    const style =
      source === 'deterministic'
        ? { color: token.colorSuccess, background: token.colorSuccessBg, borderColor: token.colorSuccess }
        : source === 'llm'
          ? { color: token.colorWarning, background: token.colorWarningBg, borderColor: token.colorWarning }
          : { color: token.colorTextSecondary, background: token.colorFillQuaternary, borderColor: token.colorBorder }
    return <Tag style={style}>{source}</Tag>
  }

  const planSteps = useMemo(() => {
    if (!plan?.plan?.steps) return []
    return plan.plan.steps.map((s) => {
      const name = typeof s.name === 'string' ? s.name : '?'
      const output = typeof s.output === 'string' && s.output ? s.output : null
      return { name, output }
    })
  }, [plan])

  const hasUnbound = !!resolveResult && resolveResult.unbound_ports.length > 0

  return (
    <div style={{ display: 'flex', gap: 16, alignItems: 'stretch' }}>
      {/* 左列：图谱 + 计划预览 + 执行结果 */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <PageHeader
          title={t('menu.capability')}
          description={t('cap.desc')}
          extra={
            <Space wrap>
              <Select
                placeholder={t('cap.selectOntology')}
                style={{ width: 220 }}
                onChange={(id) => void loadVersions(Number(id))}
                options={ontologies.map((o) => ({ value: o.id, label: o.name }))}
              />
              <Select
                placeholder={t('cap.selectVersion')}
                style={{ width: 200 }}
                value={versionId}
                onChange={setVersionId}
                options={versions
                  .filter((v) => v.status === 'published')
                  .map((v) => ({ value: v.id, label: `${v.version_label}（published）` }))}
              />
              <Button icon={<ClusterOutlined />} onClick={() => versionId != null && void loadGraph(versionId)}>
                {t('common.refresh')}
              </Button>
            </Space>
          }
        />

        {graphData && graphData.nodes.length > 0 ? (
          <>
            <GraphCanvas data={graphData} loading={graphLoading} height={480} />
            <GraphLegendCard
              typeCounts={trackCounts}
              labels={{ ontology: t('cap.legend.ontology'), code: t('cap.legend.code') }}
              legendTitle={t('cap.legend.title')}
              defaultOpen
            />
            {graph && graph.conflicts.length > 0 && (
              <Alert
                style={{ marginTop: 8 }}
                type="warning"
                showIcon
                message={graph.conflicts.join('；')}
              />
            )}
          </>
        ) : (
          <Empty description={t('cap.graph.empty')} />
        )}

        {/* 计划预览 */}
        <Card title={t('cap.plan.title')} size="small" style={{ marginTop: 16 }}>
          {plan ? (
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              <Space wrap>
                <Typography.Text type="secondary">{t('cap.plan.source')}：</Typography.Text>
                {sourceTag(plan.source)}
                {plan.llm_reason && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {plan.llm_reason}
                  </Typography.Text>
                )}
              </Space>
              {planSteps.length > 0 && (
                <Timeline
                  items={planSteps.map((s, i) => ({
                    key: i,
                    children: (
                      <Typography.Text style={{ fontSize: 13 }}>
                        {s.name}
                        {s.output && (
                          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                            {' '}
                            → {s.output}
                          </Typography.Text>
                        )}
                      </Typography.Text>
                    ),
                  }))}
                />
              )}
              <Space wrap>
                <Typography.Text type="secondary">{t('cap.plan.targets')}：</Typography.Text>
                {(plan.plan?.targets ?? []).map((tgt) => (
                  <Tag key={tgt}>{tgt}</Tag>
                ))}
              </Space>
              {(plan.plan?.pruned ?? []).length > 0 && (
                <Space wrap>
                  <Typography.Text type="secondary">{t('cap.plan.pruned')}：</Typography.Text>
                  {plan.plan?.pruned.map((p) => (
                    <Tag key={p} style={{ color: token.colorTextSecondary, borderColor: token.colorBorder }}>
                      {p}
                    </Tag>
                  ))}
                </Space>
              )}
            </Space>
          ) : (
            <Typography.Text type="secondary">{t('cap.plan.empty')}</Typography.Text>
          )}
        </Card>

        {/* 执行结果 */}
        {run && (
          <Card title={t('cap.run.title')} size="small" style={{ marginTop: 16 }}>
            <Space direction="vertical" size={12} style={{ width: '100%' }}>
              {run.conflicts.length > 0 && <Alert type="warning" showIcon message={run.conflicts.join('；')} />}
              <div>
                <Typography.Text strong style={{ fontSize: 13 }}>
                  {t('cap.run.trace')}
                </Typography.Text>
                <div style={{ marginTop: 8 }}>
                  <Timeline
                    items={run.trace.map((step, i) => ({
                      key: i,
                      children: <Typography.Text style={{ fontSize: 13 }}>{step}</Typography.Text>,
                    }))}
                  />
                </div>
              </div>
              <Typography.Paragraph
                code
                style={{ fontSize: 12, margin: 0, whiteSpace: 'pre-wrap', maxHeight: 320, overflowY: 'auto' }}
              >
                {JSON.stringify(run.results, null, 2)}
              </Typography.Paragraph>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {t('cap.run.events', { n: run.events.length })}
              </Typography.Text>
            </Space>
          </Card>
        )}
      </div>

      {/* 右列：自然语言编排 */}
      <SettingsSideCard title={t('cap.nl')}>
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <Select
            allowClear
            placeholder={t('cap.nl.bindVersion')}
            style={{ width: '100%' }}
            value={nlVersionId}
            onChange={(v) => setNlVersionId(v ?? null)}
            options={versions.map((v) => ({ value: v.id, label: v.version_label }))}
          />
          <Input.TextArea
            rows={4}
            value={nlText}
            onChange={(e) => setNlText(e.target.value)}
            placeholder={t('cap.nl.placeholder')}
          />
          <Button type="primary" block loading={resolving} disabled={!nlText.trim()} onClick={() => void doResolve()}>
            {t('cap.nl.parse')}
          </Button>

          {resolveResult && (
            <>
              <Space direction="vertical" size={4} style={{ width: '100%' }}>
                <Space wrap>
                  <Typography.Text type="secondary">{t('cap.nl.goal')}：</Typography.Text>
                  <Tag color="processing" style={{ color: token.colorPrimary, borderColor: token.colorPrimary }}>
                    {resolveResult.goal}
                  </Tag>
                </Space>
                {resolveResult.reason && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {t('cap.nl.reason')}：{resolveResult.reason}
                  </Typography.Text>
                )}
              </Space>

              {resolveResult.matched_instances.length > 0 && (
                <div>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {t('cap.nl.matched')}
                  </Typography.Text>
                  <Space direction="vertical" size={2} style={{ marginTop: 4 }}>
                    {resolveResult.matched_instances.map((m) => (
                      <Typography.Text key={m.instance_id} style={{ fontSize: 12 }}>
                        {m.name} <Tag style={{ fontSize: 11 }}>{m.concept}</Tag>
                      </Typography.Text>
                    ))}
                  </Space>
                </div>
              )}

              <div>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {t('cap.nl.facts')}
                </Typography.Text>
                <Space direction="vertical" size={8} style={{ width: '100%', marginTop: 4 }}>
                  {Object.entries(resolveResult.facts).map(([port, f]) => (
                    <div key={port}>
                      <Space wrap size={4}>
                        <Typography.Text style={{ fontSize: 12 }}>{port}</Typography.Text>
                        <Tag style={{ fontSize: 11 }}>{f.source}</Tag>
                        {f.llm_extracted && <Tag color="warning">{t('cap.facts.llm')}</Tag>}
                      </Space>
                      <Input.TextArea
                        rows={1}
                        style={{ fontSize: 12, marginTop: 2, fontFamily: 'monospace' }}
                        value={factDrafts[port] ?? ''}
                        onChange={(e) => setFactDrafts((prev) => ({ ...prev, [port]: e.target.value }))}
                      />
                    </div>
                  ))}
                </Space>
              </div>

              {hasUnbound && (
                <Alert
                  type="warning"
                  showIcon
                  message={t('cap.unbound', { ports: resolveResult.unbound_ports.join(', ') })}
                  description={t('cap.unbound.fill')}
                />
              )}

              <Space direction="vertical" size={8} style={{ width: '100%' }}>
                <Button
                  type="primary"
                  icon={<PlayCircleOutlined />}
                  block
                  loading={running}
                  onClick={() => void doRun()}
                >
                  {t('cap.nl.execute')}
                </Button>
                <Button
                  icon={<ThunderboltOutlined />}
                  block
                  loading={planning}
                  onClick={() => void doPlan()}
                >
                  {t('cap.nl.planDry')}
                </Button>
              </Space>
            </>
          )}
        </Space>
      </SettingsSideCard>
    </div>
  )
}
