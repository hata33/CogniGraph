/**
 * Evaluation Lab（独立评估工作台）
 *
 * 数据集（创建 / 合成 / 删除）→ 运行实验（RAG 三模式对照）→ 结果详情（含归因与人工复核）→ 实验对比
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

const statusLabels = {
  passed: '通过', failed: '失败', partial: '部分评估', skipped: '跳过', error: '错误',
}

function percent(value?: number | null) {
  return value == null ? '不可用' : (value * 100).toFixed(1) + '%'
}

function rates(row: EvaluationRates & { pass_rate: number }) {
  if (row.protocol !== 'v3' || !row.status_counts) return <Tag>旧口径 {percent(row.pass_rate)}</Tag>
  const counts = row.status_counts
  return (
    <div>
      <strong>有效通过率 {percent(row.valid_pass_rate)}</strong> · 覆盖率 {percent(row.eval_coverage)}
      <div><Typography.Text type="secondary">
        {(Object.keys(statusLabels) as EvaluationStatus[]).map(key => statusLabels[key] + ' ' + counts[key]).join(' · ')}
      </Typography.Text></div>
    </div>
  )
}

function verdict(row: CaseResult) {
  const state = row.status ?? (row.passed ? 'passed' : 'failed')
  const reason = row.error || row.scores.filter(s => s.passed == null).map(s =>
    [s.evaluator, s.detail.error ?? s.detail.skipped ?? s.detail.status ?? '未评分'].join(' ')
  ).join(' · ')
  return <div>
    <Tag color={state === 'passed' ? 'green' : state === 'failed' || state === 'error' ? 'red' : 'orange'}>
      {statusLabels[state]}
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
      message.success('已保存为新版本（旧版本与实验结果不受影响）')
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
          新建示例数据集
        </Button>
        <Button
          icon={<RobotOutlined />}
          loading={busy}
          onClick={() => wrap(async () => {
            await evalApi.synthesize(10)
            await load()
          })}
        >
          从知识库合成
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
          { title: '数据集', dataIndex: 'dataset_id', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: '名称', dataIndex: 'name' },
          { title: '类型', dataIndex: 'kind', width: 90, render: (k: string) => <Tag>{k}</Tag> },
          { title: 'Case 数', dataIndex: 'case_count', width: 80 },
          {
            title: '操作',
            width: 180,
            render: (_: unknown, r: EvalDataset) => (
              <Space size={4}>
                <Button size="small" type="link" onClick={() => openCaseEditor(r)}>编辑案例</Button>
                <Popconfirm title="删除该数据集？" onConfirm={() => wrap(async () => { await evalApi.deleteDataset(r.dataset_id); await load() })}>
                  <Button size="small" danger type="link">删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
        locale={{ emptyText: <Empty description="先合成或新建数据集" /> }}
      />
    </Space>
  )

  const runTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Select
          placeholder="选择数据集"
          style={{ width: 220 }}
          value={runDataset}
          onChange={setRunDataset}
          options={datasets.map((d) => ({ value: d.dataset_id, label: `${d.name} (${d.case_count ?? d.cases?.length ?? '?'} cases)` }))}
        />
        <Input placeholder="实验标签" value={runLabel} onChange={(e) => setRunLabel(e.target.value)} style={{ width: 180 }} />
        <Select
          value={provider}
          onChange={(v) => setProvider(v)}
          style={{ width: 200 }}
          options={providers.map((p) => ({
            value: p.provider as 'native' | 'deepeval',
            label: p.provider === 'native' ? 'Native（自研）' : `DeepEval${p.deepeval_version ? ` ${p.deepeval_version}` : ''}`,
            disabled: false,
          }))}
        />
        {provider === 'native' ? (
          <>
            <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} options={[
              { value: 'bm25', label: 'BM25' },
              { value: 'vector', label: '向量' },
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
          { value: 'off', label: '仅确定性' },
          { value: 'on', label: '+LLM 裁判' },
        ]} optionType="button" />
        <Button type="primary" loading={busy} disabled={!runDataset} onClick={run}>
          运行实验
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
          { title: '实验', dataIndex: 'experiment_id', width: 140, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: '标签', dataIndex: 'label' },
          { title: '目标', dataIndex: 'target_type', width: 80, render: (t: string) => <Tag>{t}</Tag> },
          { title: '评估结果', render: (_, row) => rates(row) },
          { title: '均分', dataIndex: 'mean_score', render: (v: number, row) => row.eval_coverage === 0 ? '—' : v, width: 80 },
          { title: 'Case', dataIndex: 'n_cases', width: 60 },
        ]}
        locale={{ emptyText: <Empty description="运行一个实验后这里会出现记录" /> }}
      />
      <Typography.Text type="secondary">
        可用评估器：{evaluators.map((e) => e.type).join(' · ') || '—'}
      </Typography.Text>
      {compareSel.length >= 2 && (
        <Button type="primary" onClick={doCompare} loading={busy}>
          对比选中 {compareSel.length} 个实验
        </Button>
      )}
      {compare && (
        <Card size="small" type="inner" title={compare.best ? `同组最优 · ${compare.best}` : '仅展示结果，缺少可同组排名的有效实验'}>
          <Table
            rowKey="experiment_id"
            size="small"
            pagination={false}
            dataSource={compare.rows}
            columns={[
              { title: '标签', dataIndex: 'label' },
              { title: '数据集', dataIndex: 'dataset_id' },
              { title: '评估结果', render: (_, row) => rates(row) },
              { title: '有效通过率差距', dataIndex: 'pass_rate_gap', render: percent },
              { title: '均分', dataIndex: 'mean_score', render: (v: number, row) => row.eval_coverage === 0 ? '—' : v },
              { title: 'P95 延迟', dataIndex: 'p95_ms', render: (v: number) => `${v}ms` },
              { title: '主要归因', dataIndex: 'top_attribution', render: (a: string) => <Tag color={ATTR_COLORS[a] ?? 'default'}>{a}</Tag> },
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
          { key: 'datasets', label: '数据集', children: datasetsTab },
          { key: 'experiments', label: '实验与对比', children: runTab },
        ]}
      />

      {/* ---- 实验详情抽屉（含归因与人工复核） ---- */}
      <Modal
        title={detail ? `实验 ${detail.experiment_id}` : ''}
        open={detail != null}
        onCancel={() => setDetail(null)}
        footer={null}
        width={900}
      >
        {detail && (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Space size={24} wrap>
              {rates(detail.result)}
              <Statistic title="均分" value={detail.result.eval_coverage === 0 ? '不可用' : detail.result.mean_score.toFixed(3)} />
              <Statistic title="P95" value={detail.result.latency_p95_ms} suffix="ms" />
              {detail.result.human_reviewed != null && detail.result.human_reviewed > 0 && (
                <Statistic title="人工复核通过率" value={((detail.result.human_pass_rate ?? 0) * 100).toFixed(0) + '%'} suffix={`(${detail.result.human_reviewed} 例)`} />
              )}
            </Space>
            <Descriptions
              size="small"
              column={2}
              items={[
                { key: 'pe', label: '各评估器', children: Object.entries(detail.result.per_evaluator).map(([k, v]) => `${k}=${v.toFixed(3)}`).join('  ') || '—' },
                { key: 'ac', label: '归因分布', children: Object.entries(detail.result.attribution_counts).map(([k, v]) => `${k}×${v}`).join('  ') || '—' },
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
                  title: '机器判定',
                  width: 145,
                  render: (_, row) => verdict(row),
                },
                {
                  title: '人工复核',
                  width: 150,
                  render: (_: unknown, r: CaseResult) =>
                    r.human_passed == null ? (
                      <Space size={4}>
                        <Button size="small" icon={<CheckOutlined />} onClick={() => review(r.case_id, true)}>对</Button>
                        <Button size="small" danger icon={<CloseOutlined />} onClick={() => review(r.case_id, false)}>错</Button>
                      </Space>
                    ) : (
                      <Tag color={r.human_passed ? 'green' : 'red'}>{r.human_passed ? '人工：对' : '人工：错'}</Tag>
                    ),
                },
                {
                  title: '归因',
                  width: 130,
                  render: (_: unknown, r: CaseResult) =>
                    r.attribution ? <Tag color={ATTR_COLORS[r.attribution.category] ?? 'default'}>{r.attribution.category}</Tag> : '—',
                },
                { title: '输出', dataIndex: 'output', ellipsis: true, render: (v: unknown) => <Typography.Text code style={{ fontSize: 12 }}>{JSON.stringify(v)?.slice(0, 60)}</Typography.Text> },
              ]}
            />
            <Alert type="info" showIcon message="人工复核与机器判定并存：机器 pass_rate 不被覆盖，human_pass_rate 单独计算。模型裁判的 reason 在每个 case 的 scores 里，可对照复核。" />
          </Space>
        )}
      </Modal>

      {/* ---- 案例编辑抽屉 ---- */}
      <Drawer
        title={editing ? `编辑案例 · ${editing.name}（保存为新版本）` : '编辑案例'}
        open={editing != null}
        onClose={() => setEditing(null)}
        width={640}
        footer={
          <Space>
            <Button type="primary" loading={busy} onClick={saveCasesAsNewVersion}>
              保存为新版本
            </Button>
            <Typography.Text type="secondary">旧版本与已有实验结果不受影响</Typography.Text>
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
