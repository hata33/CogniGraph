/**
 * RAG Playground（检索实验工作台）
 *
 * V0.8：统一检索协议——Native（bm25/vector/hybrid）与 LightRAG（naive/local/global/hybrid/mix）
 * 同一界面切换；多方案并排对照（八方案）；LightRAG 实体/关系展示；图谱索引生命周期管理。
 */

import { ApartmentOutlined, DatabaseOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Empty,
  Input,
  InputNumber,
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
import { useCallback, useEffect, useState } from 'react'

import { errorText, ragApi } from '../api/client'
import type { GraphIndexInfo, RagCompareResult, RagHit, UnifiedCompareResult, UnifiedSearchResult } from '../types'

const NATIVE_MODES = ['bm25', 'vector', 'hybrid']
const LIGHTRAG_MODES = [
  { value: 'naive', label: 'naive（纯向量）' },
  { value: 'local', label: 'local（实体邻域）' },
  { value: 'global', label: 'global（主题）' },
  { value: 'hybrid', label: 'hybrid（关键词双路）' },
  { value: 'mix', label: 'mix（全混合）' },
]

export default function RagPlayground() {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [indexes, setIndexes] = useState<{ name: string; embedder: string; chunk_count: number; build_ms: number }[]>([])
  const [graphIndexes, setGraphIndexes] = useState<GraphIndexInfo[]>([])
  const [graphName, setGraphName] = useState('risk-graph')
  const [query, setQuery] = useState('资产负债率超过多少算高风险')
  const [provider, setProvider] = useState<'native' | 'lightrag'>('native')
  const [mode, setMode] = useState('hybrid')
  const [rewrite, setRewrite] = useState(false)
  const [rerankMode, setRerankMode] = useState<string>('on')
  const [topK, setTopK] = useState(5)
  const [unified, setUnified] = useState<UnifiedSearchResult | null>(null)
  const [compare, setCompare] = useState<RagCompareResult | null>(null)
  const [unifiedCompare, setUnifiedCompare] = useState<UnifiedCompareResult | null>(null)

  const load = useCallback(async () => {
    try {
      setIndexes((await ragApi.indexes()).indexes)
      setGraphIndexes((await ragApi.graphIndexes()).indexes)
    } catch (e) {
      setError(errorText(e))
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const wrap = useCallback(async (fn: () => Promise<void>) => {
    setBusy(true)
    setError(null)
    try {
      await fn()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }, [])

  const build = () =>
    wrap(async () => {
      await ragApi.build(false)
      await load()
    })

  const rebuild = () =>
    wrap(async () => {
      await ragApi.build(true)
      await load()
    })

  const search = () =>
    wrap(async () => {
      const rerank: boolean = rerankMode !== 'off'
      setUnified(
        await ragApi.unifiedSearch({
          query,
          provider,
          mode,
          top_k: topK,
          rerank: provider === 'native' ? rerank : undefined,
          rewrite: provider === 'native' ? rewrite : undefined,
          only_context: provider === 'lightrag',
        }),
      )
    })

  const doCompare = () =>
    wrap(async () => setCompare(await ragApi.compare({ query, top_k: topK })))

  const doUnifiedCompare = () =>
    wrap(async () => setUnifiedCompare(await ragApi.unifiedCompare({ query, top_k: topK })))

  const rebuildGraph = () =>
    wrap(async () => {
      await ragApi.graphBuild(graphName, { force: true })
      await load()
    })

  const indexTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Button icon={<ReloadOutlined />} onClick={() => wrap(build)}>
          构建 / 加载索引
        </Button>
        <PopconfirmRebuild onConfirm={() => wrap(rebuild)} />
        <Typography.Text type="secondary">
          无密钥时用 Hashing 嵌入（baseline）；配置 DASHSCOPE_API_KEY 后自动升级真 embedding，需强制重建。
        </Typography.Text>
      </Space>
      <Table
        rowKey="name"
        size="small"
        pagination={false}
        dataSource={indexes}
        columns={[
          { title: '索引', dataIndex: 'name' },
          { title: 'Embedder', dataIndex: 'embedder', render: (v: string) => <Tag color={v.startsWith('hashing') ? 'orange' : 'green'}>{v}</Tag> },
          { title: 'Chunk 数', dataIndex: 'chunk_count', width: 100 },
          { title: '构建耗时', dataIndex: 'build_ms', width: 100, render: (v: number) => `${v}ms` },
        ]}
        locale={{ emptyText: <Empty description="上传文档后点「构建」生成索引" /> }}
      />
      <Card size="small" type="inner" title={<Space><ApartmentOutlined />图谱索引（LightRAG）</Space>}>
        <Space wrap style={{ marginBottom: 12 }}>
          <Input style={{ width: 200 }} value={graphName} onChange={(e) => setGraphName(e.target.value)} addonBefore="索引名" />
          <Popconfirm title="重建会删除当前图谱并重新抽取（消耗 LLM 调用），继续？" onConfirm={rebuildGraph}>
            <Button icon={<DatabaseOutlined />} loading={busy}>
              构建图谱
            </Button>
          </Popconfirm>
        </Space>
        <Table
          rowKey="name"
          size="small"
          pagination={false}
          dataSource={graphIndexes}
          columns={[
            { title: '索引', dataIndex: 'name' },
            {
              title: '状态',
              dataIndex: 'status',
              width: 90,
              render: (s: GraphIndexInfo['status']) => (
                <Tag color={s === 'ready' ? 'green' : s === 'failed' ? 'red' : s === 'building' ? 'blue' : 'default'}>{s}</Tag>
              ),
            },
            { title: '代数', dataIndex: 'generation', width: 60 },
            { title: '文档', dataIndex: 'doc_count', width: 70 },
            {
              title: '文档明细',
              dataIndex: 'documents',
              width: 200,
              render: (d: GraphIndexInfo['documents']) =>
                d ? Object.entries(d).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>) : '—',
            },
            { title: 'Embedder', dataIndex: 'embedder', width: 110, render: (v: string | null) => v ?? '—' },
            { title: '维度', dataIndex: 'embedding_dim', width: 70, render: (v: number | null) => v ?? '—' },
            { title: '耗时', dataIndex: 'build_ms', width: 90, render: (v: number | null) => (v != null ? `${v}ms` : '—') },
            {
              title: '错误',
              dataIndex: 'error',
              ellipsis: true,
              render: (v: string | null) => (v ? <Typography.Text type="danger" style={{ fontSize: 12 }}>{v}</Typography.Text> : '—'),
            },
          ]}
          locale={{ emptyText: <Empty description="上传文档时选择 lightrag/dual 索引模式，或在此手动构建" /> }}
        />
      </Card>
    </Space>
  )

  const searchTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Input
          style={{ width: 400 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onPressEnter={search}
          placeholder="输入检索问题"
        />
        <Radio.Group
          value={provider}
          onChange={(e) => {
            const p = e.target.value as 'native' | 'lightrag'
            setProvider(p)
            setMode(p === 'native' ? 'hybrid' : 'local')
          }}
          optionType="button"
          options={[
            { value: 'native', label: 'Native RAG' },
            { value: 'lightrag', label: 'LightRAG' },
          ]}
        />
        {provider === 'native' ? (
          <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} optionType="button" options={NATIVE_MODES.map((m) => ({ value: m, label: m }))} />
        ) : (
          <Select value={mode} onChange={setMode} style={{ width: 180 }} options={LIGHTRAG_MODES} />
        )}
        <span>top_k</span>
        <InputNumber min={1} max={20} value={topK} onChange={(v) => setTopK(v ?? 5)} />
        {provider === 'native' && (
          <>
            <Checkbox checked={rewrite} onChange={(e) => setRewrite(e.target.checked)}>
              LLM 改写
            </Checkbox>
            <Select value={rerankMode} onChange={setRerankMode} style={{ width: 130 }} options={[
              { value: 'on', label: '确定性重排' },
              { value: 'api', label: 'API 重排' },
              { value: 'off', label: '关闭重排' },
            ]} />
          </>
        )}
        <Button type="primary" icon={<SearchOutlined />} loading={busy} onClick={search}>
          检索
        </Button>
      </Space>
      {unified && (
        <>
          <Space size={24} wrap>
            <Statistic title="引擎" value={unified.provider} />
            <Statistic title="模式" value={unified.mode} />
            <Statistic title="命中" value={unified.hits.length} />
            <Statistic title="耗时" value={`${unified.latency_ms}ms`} />
          </Space>
          {unified.warnings.length > 0 && (
            <Alert type="warning" showIcon message={unified.warnings.join('；')} />
          )}
          <Table
            rowKey={(_, i) => String(i)}
            size="small"
            pagination={false}
            dataSource={unified.hits}
            columns={[
              { title: '#', width: 40, render: (_: unknown, __: unknown, i: number) => i + 1 },
              { title: '来源', dataIndex: 'source', width: 180, render: (v: string | null) => v ?? '—' },
              ...(unified.provider === 'native'
                ? ([
                    { title: 'chunk_id', dataIndex: 'chunk_id', width: 80 },
                    {
                      title: '分数',
                      dataIndex: 'score',
                      width: 90,
                      render: (v: number | null) => (v != null ? v.toFixed(4) : '—'),
                    },
                    {
                      title: '各路原始分',
                      dataIndex: 'rank_scores',
                      width: 180,
                      render: (rs: Record<string, number>) =>
                        Object.entries(rs).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>),
                    },
                  ] as const)
                : [
                    {
                      title: '引用',
                      dataIndex: 'reference_id',
                      width: 70,
                      render: (v: string | null) => v ?? '—',
                    },
                  ]),
              { title: '内容', dataIndex: 'content', ellipsis: true },
            ]}
          />
          {unified.entities && unified.entities.length > 0 && (
            <Card size="small" type="inner" title={`实体（${unified.entities.length}）`}>
              <Space wrap>
                {unified.entities.map((e, i) => (
                  <Tag key={i} color="blue">
                    {e.entity_name}
                    {e.entity_type ? ` · ${e.entity_type}` : ''}
                  </Tag>
                ))}
              </Space>
            </Card>
          )}
          {unified.relations && unified.relations.length > 0 && (
            <Card size="small" type="inner" title={`关系（${unified.relations.length}）`}>
              <Table
                rowKey={(_, i) => String(i)}
                size="small"
                pagination={false}
                dataSource={unified.relations}
                columns={[
                  { title: '源', dataIndex: 'src_id', width: 140 },
                  { title: '→', width: 30, render: () => '→' },
                  { title: '目标', dataIndex: 'tgt_id', width: 140 },
                  { title: '关键词', dataIndex: 'keywords', width: 160 },
                  { title: '描述', dataIndex: 'description', ellipsis: true },
                ]}
              />
            </Card>
          )}
          {unified.context && (
            <Card size="small" type="inner" title="上下文（Agent 将收到的证据文本）">
              <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0, fontSize: 12, maxHeight: 240, overflow: 'auto' }}>
                {unified.context}
              </Typography.Paragraph>
            </Card>
          )}
          {unified.provider === 'lightrag' && (
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }}>
              LightRAG 命中不带 native chunk_id 与分数量纲——协议中这些字段为空是诚实缺失，不与 Native 分数直接比较。
            </Typography.Paragraph>
          )}
        </>
      )}
    </Space>
  )

  const compareTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Input style={{ width: 420 }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="同一查询跑三模式" />
        <Button onClick={doCompare} loading={busy} disabled={!query}>
          三模式对照
        </Button>
        <Button type="primary" onClick={doUnifiedCompare} loading={busy} disabled={!query}>
          八方案对照（含 LightRAG）
        </Button>
      </Space>
      {compare && (
        <>
          <Table
            rowKey={(r) => r.mode}
            size="small"
            pagination={false}
            dataSource={Object.entries(compare.results).map(([m, v]) => ({ mode: m, hits: v.hits }))}
            columns={[
              { title: '模式', dataIndex: 'mode', render: (m: string) => <Tag color={m === 'hybrid' ? 'blue' : 'default'}>{m}</Tag> },
              { title: '命中', dataIndex: 'hits', render: (hits: RagHit[]) => hits.length },
              {
                title: 'Top 命中',
                dataIndex: 'hits',
                render: (hits: RagHit[]) => hits.map((h) => <Tag key={h.chunk_id}>{h.chunk_id}</Tag>),
              },
            ]}
          />
          <Card size="small" title="重叠度">
            {Object.entries(compare.overlap).map(([k, v]) => (
              <Tag key={k}>
                {k}: {v as number}
              </Tag>
            ))}
          </Card>
        </>
      )}
      {unifiedCompare && (
        <Table
          rowKey={(r) => r[0]}
          size="small"
          pagination={false}
          dataSource={Object.entries(unifiedCompare.results)}
          columns={[
            {
              title: '方案',
              render: (_, [k]) => {
                const [p, m] = k.split(':')
                return (
                  <Space>
                    <Tag color={p === 'native' ? 'blue' : 'purple'}>{p}</Tag>
                    <Tag>{m}</Tag>
                  </Space>
                )
              },
            },
            {
              title: '状态',
              render: (_, [, v]) =>
                v.warnings.length > 0 ? (
                  <Typography.Text type="warning" style={{ fontSize: 12 }}>
                    {v.warnings[0].slice(0, 60)}
                  </Typography.Text>
                ) : (
                  <Tag color="green">ok</Tag>
                ),
            },
            { title: '命中数', render: (_, [, v]) => v.hits.length, width: 80 },
            { title: '耗时', render: (_, [, v]) => `${v.latency_ms}ms`, width: 90 },
            {
              title: 'Top 内容摘要',
              render: (_, [, v]) =>
                v.hits.slice(0, 2).map((h, i) => (
                  <Typography.Text key={i} style={{ fontSize: 12, display: 'block' }} ellipsis>
                    {h.content.slice(0, 60)}
                  </Typography.Text>
                )),
            },
          ]}
        />
      )}
      {unifiedCompare && (
        <Card size="small" title="Native 重叠度">
          {Object.entries(unifiedCompare.native_overlap).map(([k, v]) => (
            <Tag key={k}>
              {k}: {v}
            </Tag>
          ))}
        </Card>
      )}
      {unifiedCompare && (
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }}>
          LightRAG 方案在无模型密钥或未建图时会如实显示 warning（不伪造结果）；native 与 lightrag 的分数量纲不可比，对照看内容与来源。
        </Typography.Paragraph>
      )}
    </Space>
  )

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        RAG Playground
      </Typography.Title>
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}
      <Tabs
        items={[
          { key: 'index', label: '索引管理', children: indexTab },
          { key: 'search', label: '检索测试', children: searchTab },
          { key: 'compare', label: '模式对照', children: compareTab },
        ]}
      />
    </Space>
  )
}

function PopconfirmRebuild({ onConfirm }: { onConfirm: () => void }) {
  return (
    <Popconfirm title="强制重建会清掉当前索引并重算全部向量，继续？" onConfirm={onConfirm}>
      <Button icon={<DatabaseOutlined />} danger>
        强制重建
      </Button>
    </Popconfirm>
  )
}
