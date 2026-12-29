/**
 * Evaluation Lab（独立评估工作台）
 *
 * 数据集（创建 / 合成 / 删除）→ {t('eval.run')}（RAG 三模式对照）→ 结果详情（含归因与人工复核）→ 实验对比
 */

import { CheckOutlined, CloseOutlined, PlusOutlined, RobotOutlined } from '@ant-design/icons'
import {
  Alert,
  Button,
  Card,
  Drawer,
  Descriptions,
  Empty,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Radio,
  Select,
  Space,
  Statistic,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd'
import { App as AntApp } from 'antd'
import { useCallback, useEffect, useState } from 'react'

import { evalApi, evalVersionApi, errorText, providerApi } from '../api/client'
import { useT } from '../i18n'
import { useLocaleStore } from '../i18n/locale'
import { zh as zhDict } from '../i18n/zh'
import { en as enDict } from '../i18n/en'
import type {
  CaseResult,
  CompareResult,
  EvalDataset,
  EvalExperimentDetail,
  EvalExperimentSummary,
  EvalProviderInfo,
  EvaluatorInfo,
  EvaluationRates,
  EvaluationStatus,
} from '../types'

const statusLabelsZh = { passed: '通过', failed: '失败', partial: '部分评估', skipped: '跳过', error: '错误' }
const statusLabelsEn = { passed: 'passed', failed: 'failed', partial: 'partial', skipped: 'skipped', error: 'error' }


// 模块级 helper 用 tr：直接查字典（zustand 组件外读 locale），与组件内 useT 同语义
function tr(key: string, params?: Record<string, string | number>) {
  const locale = useLocaleStore.getState().locale
  const text = ((locale === 'en' ? enDict : zhDict) as Record<string, string>)[key] ?? (zhDict as Record<string, string>)[key] ?? key
  if (!params) return text as string
  return (text as string).replace(/\{(\w+)\}/g, (_, n) => String(params[n] ?? `{${n}}`))
}

function percent(value?: number | null) {
  return value == null ? tr('eval.na') : (value * 100).toFixed(1) + '%'
}

function rates(row: EvaluationRates & { pass_rate: number }) {
  if (row.protocol !== 'v3' || !row.status_counts) return <Tag>{tr('eval.legacyRate')} {percent(row.pass_rate)}</Tag>
  const counts = row.status_counts
  return (
    <div>
      <strong>{tr('eval.validPassRate')} {percent(row.valid_pass_rate)}</strong> · {tr('eval.coverage')} {percent(row.eval_coverage)}
      <div><Typography.Text type="secondary">
        {(Object.keys(statusLabelsZh) as EvaluationStatus[]).map(key => (useLocaleStore.getState().locale === 'en' ? statusLabelsEn : statusLabelsZh)[key] + ' ' + counts[key]).join(' · ')}
      </Typography.Text></div>
    </div>
  )
}

function verdict(row: CaseResult) {
  const state = row.status ?? (row.passed ? 'passed' : 'failed')
  const reason = row.error || row.scores.filter(s => s.passed == null).map(s =>
    [s.evaluator, s.detail.error ?? s.detail.skipped ?? s.detail.status ?? tr('eval.unscored')].join(' ')
  ).join(' · ')
  return <div>
    <Tag color={state === 'passed' ? 'green' : state === 'failed' || state === 'error' ? 'red' : 'orange'}>
      {(useLocaleStore.getState().locale === 'en' ? statusLabelsEn : statusLabelsZh)[state]}
    </Tag>
    {reason && <div>{reason}</div>}
  </div>
}

const ATTR_COLORS: Record<string, string> = {
  none: 'green',
  no_retrieval: 'red',
  low_rank: 'orange',
  bad_args: 'volcano',
  budget: 'purple',
  model_error: 'default',
  target_error: 'red',
  unknown: 'default',
}

export default function EvaluationLab() {
  const { t } = useT()
  const { message } = AntApp.useApp()
  const [error, setError] = useState<string | null>(null)
  const [datasets, setDatasets] = useState<EvalDataset[]>([])
  const [experiments, setExperiments] = useState<EvalExperimentSummary[]>([])
  const [evaluators, setEvaluators] = useState<EvaluatorInfo[]>([])
  const [busy, setBusy] = useState(false)

  // 运行表单
  const [runDataset, setRunDataset] = useState<string | undefined>()
  const [runLabel, setRunLabel] = useState('')
  const [mode, setMode] = useState('hybrid')
  const [topK, setTopK] = useState(3)
  const [metric, setMetric] = useState('recall')
  const [useJudge, setUseJudge] = useState(false)
  const [provider, setProvider] = useState<'native' | 'deepeval'>('native')
  const [providers, setProviders] = useState<EvalProviderInfo[]>([])

  // 详情 / 对比
  const [detail, setDetail] = useState<EvalExperimentDetail | null>(null)
  const [compareSel, setCompareSel] = useState<string[]>([])
  const [compare, setCompare] = useState<CompareResult | null>(null)
  const [editing, setEditing] = useState<EvalDataset | null>(null)
  const [editText, setEditText] = useState('')

  const load = useCallback(async () => {
    try {
      const [ds, ex, ev, pv] = await Promise.all([
        evalApi.datasets(),
        evalApi.experiments(),
        evalApi.evaluators(),
        providerApi.list().catch(() => ({ providers: [] as EvalProviderInfo[] })),
      ])
      setDatasets(ds.datasets)
      setExperiments(ex.experiments)
      setEvaluators(ev.evaluators)
      setProviders(pv.providers)
    } catch (e) {
      setError(errorText(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const wrap = useCallback(
    async (fn: () => Promise<void>) => {
      setBusy(true)
      setError(null)
      try {
        await fn()
      } catch (e) {
        setError(errorText(e))
      } finally {
        setBusy(false)
      }
    },
    [],
  )

  const run = () =>
    wrap(async () => {
      if (!runDataset) return
      // V0.9.1 指标适用范围：faithfulness/contextual_recall 是问答指标 → rag_qa 目标
      // （检索目标 rag 只输出 chunk_id，不能把 id 列表当答案喂给 LLM 指标）
      const evaluators: { type: string; params?: Record<string, unknown> }[] =
        provider === 'deepeval'
          ? [
              { type: 'faithfulness', params: { threshold: 0.5 } },
              { type: 'contextual_recall', params: { threshold: 0.5 } },
            ]
          : [{ type: 'ranking', params: { metric, k: topK } }]
      if (useJudge) evaluators.push({ type: 'llm_judge', params: { criteria: '回答是否正确且完整' } })
      const targetType = provider === 'deepeval' ? 'rag_qa' : 'rag'
      const r = await evalApi.runExperiment({
        dataset_id: runDataset,
        label: runLabel || `${provider}:${mode}@${new Date().toISOString().slice(5, 16)}`,
        target_type: targetType,
        target_config: { mode, top_k: topK },
        evaluators,
        provider,
      })
      setRunLabel('')
      await load()
      setDetail(await evalApi.experiment(r.experiment_id))
    })

  const openDetail = (id: string) => wrap(async () => setDetail(await evalApi.experiment(id)))

  const review = (caseId: string, passed: boolean) =>
    wrap(async () => {
      if (!detail) return
      await evalApi.humanReview(detail.experiment_id, caseId, passed, 'lab')
      setDetail(await evalApi.experiment(detail.experiment_id))
    })

  const doCompare = () =>
    wrap(async () => setCompare(await evalApi.compare(compareSel, [])))

  const openCaseEditor = (d: EvalDataset) =>
    wrap(async () => {
      const full = await evalApi.dataset(d.dataset_id)
      setEditing(full)
      setEditText(JSON.stringify(full.cases, null, 2))
    })

  const saveCasesAsNewVersion = () =>
    wrap(async () => {
      if (!editing) return
      const cases = JSON.parse(editText)
      await evalVersionApi.newVersion(editing.dataset_id, { cases })
      message.success(t('eval.savedAsVersion'))
      setEditing(null)
      await load()
    })

  const datasetsTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Button
          icon={<PlusOutlined />}
          loading={busy}
          onClick={() =>
            wrap(async () => {
              const created = await evalApi.createDataset({
                name: `manual-${Date.now()}`,
                kind: 'rag',
                cases: [{ id: 'c1', input: '资产负债率', expected: [1] }],
              })
              await load()
              setRunDataset(created.dataset_id)
            })
          }
        >
          {t('eval.newSample')}
        </Button>
        <Button
          icon={<RobotOutlined />}
          loading={busy}
          onClick={() => wrap(async () => {
            await evalApi.synthesize(10)
            await load()
          })}
        >
          {t('eval.synthesize')}
        </Button>
        <Typography.Text type="secondary">
          合成集从当前 RAG 索引生成：每个 chunk 抽关键词为 query、期望命中该 chunk。它是链路冒烟集，不是能力评测集。
        </Typography.Text>
      </Space>
      <Table
        rowKey="dataset_id"
        size="small"
        pagination={false}
        dataSource={datasets}
        columns={[
          { title: t('eval.col.dataset'), dataIndex: 'dataset_id', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: t('eval.col.name'), dataIndex: 'name' },
          { title: t('kh.col.type'), dataIndex: 'kind', width: 90, render: (k: string) => <Tag>{k}</Tag> },
          { title: t('eval.col.cases'), dataIndex: 'case_count', width: 80 },
          {
            title: t('kh.col.actions'),
            width: 180,
            render: (_: unknown, r: EvalDataset) => (
              <Space size={4}>
                <Button size="small" type="link" onClick={() => openCaseEditor(r)}>{t('eval.editCases')}</Button>
                <Popconfirm title={t('eval.deleteDatasetConfirm')} onConfirm={() => wrap(async () => { await evalApi.deleteDataset(r.dataset_id); await load() })}>
                  <Button size="small" danger type="link">{t('common.delete')}</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
        locale={{ emptyText: <Empty description="Synthesize or create a dataset first" /> }}
      />
    </Space>
  )

  const runTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Select
          placeholder={t('eval.pickDataset')}
          style={{ width: 220 }}
          value={runDataset}
          onChange={setRunDataset}
          options={datasets.map((d) => ({ value: d.dataset_id, label: `${d.name} (${d.case_count ?? d.cases?.length ?? '?'} cases)` }))}
        />
        <Input placeholder={t('eval.labelPh')} value={runLabel} onChange={(e) => setRunLabel(e.target.value)} style={{ width: 180 }} />
        <Select
          value={provider}
          onChange={(v) => setProvider(v)}
          style={{ width: 200 }}
          options={providers.map((p) => ({
            value: p.provider as 'native' | 'deepeval',
            label: p.provider === 'native' ? t('eval.nativeProvider') : `DeepEval${p.deepeval_version ? ` ${p.deepeval_version}` : ''}`,
            disabled: false,
          }))}
        />
        {provider === 'native' ? (
          <>
            <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} options={[
              { value: 'bm25', label: 'BM25' },
              { value: 'vector', label: t('eval.vector') },
              { value: 'hybrid', label: 'Hybrid' },
            ]} optionType="button" />
            <span>top_k</span>
            <InputNumber min={1} max={10} value={topK} onChange={(v) => setTopK(v ?? 3)} />
            <Select value={metric} onChange={setMetric} style={{ width: 130 }} options={[
              { value: 'recall', label: 'Recall@K' },
              { value: 'mrr', label: 'MRR' },
              { value: 'precision', label: 'Precision@K' },
              { value: 'ndcg', label: 'NDCG@K' },
            ]} />
          </>
        ) : (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            官方指标：Faithfulness + ContextualRecall（问答目标 rag_qa：检索→生成答案再评估；无密钥时记 skipped 不计失败）
          </Typography.Text>
        )}
        <Radio.Group value={useJudge ? 'on' : 'off'} onChange={(e) => setUseJudge(e.target.value === 'on')} options={[
          { value: 'off', label: t('eval.detOnly') },
          { value: 'on', label: t('eval.withJudge') },
        ]} optionType="button" />
        <Button type="primary" loading={busy} disabled={!runDataset} onClick={run}>
          {t('eval.run')}
        </Button>
      </Space>
      <Table
        rowKey="experiment_id"
        size="small"
        pagination={{ pageSize: 8 }}
        dataSource={experiments}
        rowSelection={{ selectedRowKeys: compareSel, onChange: (keys) => setCompareSel(keys as string[]), selections: true }}
        onRow={(r) => ({ onClick: () => openDetail(r.experiment_id), style: { cursor: 'pointer' } })}
        columns={[
          { title: t('eval.col.exp'), dataIndex: 'experiment_id', width: 140, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: t('eval.col.label'), dataIndex: 'label' },
          { title: t('eval.col.target'), dataIndex: 'target_type', width: 80, render: (t: string) => <Tag>{t}</Tag> },
          { title: t('eval.col.result'), render: (_, row) => rates(row) },
          { title: t('eval.col.mean'), dataIndex: 'mean_score', render: (v: number, row) => row.eval_coverage === 0 ? '—' : v, width: 80 },
          { title: 'Case', dataIndex: 'n_cases', width: 60 },
        ]}
        locale={{ emptyText: <Empty description="Run an experiment to see records here" /> }}
      />
      <Typography.Text type="secondary">
        {t('eval.availableEvaluators')}：{evaluators.map((e) => e.type).join(' · ') || '—'}
      </Typography.Text>
      {compareSel.length >= 2 && (
        <Button type="primary" onClick={doCompare} loading={busy}>
          {t('eval.compareSelected', { n: compareSel.length })}
        </Button>
      )}
      {compare && (
        <Card size="small" type="inner" title={compare.best ? t('eval.bestInGroup', { name: compare.best }) : t('eval.noComparable')}>
          <Table
            rowKey="experiment_id"
            size="small"
            pagination={false}
            dataSource={compare.rows}
            columns={[
              { title: t('eval.col.label'), dataIndex: 'label' },
              { title: t('eval.col.dataset'), dataIndex: 'dataset_id' },
              { title: t('eval.col.result'), render: (_, row) => rates(row) },
              { title: t('eval.col.gap'), dataIndex: 'pass_rate_gap', render: percent },
              { title: t('eval.col.mean'), dataIndex: 'mean_score', render: (v: number, row) => row.eval_coverage === 0 ? '—' : v },
              { title: t('eval.col.p95'), dataIndex: 'p95_ms', render: (v: number) => `${v}ms` },
              { title: t('eval.col.topAttr'), dataIndex: 'top_attribution', render: (a: string) => <Tag color={ATTR_COLORS[a] ?? 'default'}>{a}</Tag> },
            ]}
          />
        </Card>
      )}
    </Space>
  )

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        Evaluation Lab
      </Typography.Title>
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}
      <Tabs
        items={[
          { key: 'datasets', label: t('eval.tab.datasets'), children: datasetsTab },
          { key: 'experiments', label: t('eval.tab.experiments'), children: runTab },
        ]}
      />

      {/* ---- 实验详情抽屉（含归因与人工复核） ---- */}
      <Modal
        title={detail ? t('eval.expDetail', { id: detail.experiment_id }) : ''}
        open={detail != null}
        onCancel={() => setDetail(null)}
        footer={null}
        width={900}
      >
        {detail && (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Space size={24} wrap>
              {rates(detail.result)}
              <Statistic title={t('eval.col.mean')} value={detail.result.eval_coverage === 0 ? '不可用' : detail.result.mean_score.toFixed(3)} />
              <Statistic title="P95" value={detail.result.latency_p95_ms} suffix="ms" />
              {detail.result.human_reviewed != null && detail.result.human_reviewed > 0 && (
                <Statistic title={t('eval.humanPassRate')} value={((detail.result.human_pass_rate ?? 0) * 100).toFixed(0) + '%'} suffix={`(${detail.result.human_reviewed} 例)`} />
              )}
            </Space>
            <Descriptions
              size="small"
              column={2}
              items={[
                { key: 'pe', label: t('eval.perEvaluator'), children: Object.entries(detail.result.per_evaluator).map(([k, v]) => `${k}=${v.toFixed(3)}`).join('  ') || '—' },
                { key: 'ac', label: t('eval.attrDist'), children: Object.entries(detail.result.attribution_counts).map(([k, v]) => `${k}×${v}`).join('  ') || '—' },
              ]}
            />
            <Table
              rowKey="case_id"
              size="small"
              pagination={{ pageSize: 10 }}
              dataSource={detail.result.case_results}
              columns={[
                { title: 'Case', dataIndex: 'case_id', width: 100 },
                {
                  title: t('eval.machineVerdict'),
                  width: 145,
                  render: (_, row) => verdict(row),
                },
                {
                  title: t('eval.humanReview'),
                  width: 150,
                  render: (_: unknown, r: CaseResult) =>
                    r.human_passed == null ? (
                      <Space size={4}>
                        <Button size="small" icon={<CheckOutlined />} onClick={() => review(r.case_id, true)}>{t('eval.correct')}</Button>
                        <Button size="small" danger icon={<CloseOutlined />} onClick={() => review(r.case_id, false)}>{t('eval.wrong')}</Button>
                      </Space>
                    ) : (
                      <Tag color={r.human_passed ? 'green' : 'red'}>{r.human_passed ? t('eval.humanYes') : t('eval.humanNo')}</Tag>
                    ),
                },
                {
                  title: t('eval.attrDist'),
                  width: 130,
                  render: (_: unknown, r: CaseResult) =>
                    r.attribution ? <Tag color={ATTR_COLORS[r.attribution.category] ?? 'default'}>{r.attribution.category}</Tag> : '—',
                },
                { title: t('eval.col.output'), dataIndex: 'output', ellipsis: true, render: (v: unknown) => <Typography.Text code style={{ fontSize: 12 }}>{JSON.stringify(v)?.slice(0, 60)}</Typography.Text> },
              ]}
            />
            <Alert type="info" showIcon message="人工复核与机器判定并存：机器 pass_rate 不被覆盖，human_pass_rate 单独计算。模型裁判的 reason 在每个 case 的 scores 里，可对照复核。" />
          </Space>
        )}
      </Modal>

      {/* ---- 案例编辑抽屉 ---- */}
      <Drawer
        title={editing ? t('eval.editingCase', { name: editing.name }) : t('eval.editCases')}
        open={editing != null}
        onClose={() => setEditing(null)}
        width={640}
        footer={
          <Space>
            <Button type="primary" loading={busy} onClick={saveCasesAsNewVersion}>
              {t('eval.saveAsVersion')}
            </Button>
            <Typography.Text type="secondary">{t('eval.oldVersionSafe')}</Typography.Text>
          </Space>
        }
      >
        <Input.TextArea
          rows={18}
          value={editText}
          onChange={(e) => setEditText(e.target.value)}
          style={{ fontFamily: 'monospace', fontSize: 12 }}
        />
      </Drawer>
    </Space>
  )
}
