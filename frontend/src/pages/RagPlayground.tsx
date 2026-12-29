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
import { useT } from '../i18n'
import { useLocaleStore } from '../i18n/locale'
import { zh as zhDict } from '../i18n/zh'
import { en as enDict } from '../i18n/en'
import type { GraphIndexInfo, RagCompareResult, RagHit, UnifiedCompareResult, UnifiedSearchResult } from '../types'

const NATIVE_MODES = ['bm25', 'vector', 'hybrid']
// 模块级：直查字典（组件渲染时 locale 已定）
function tr(key: string) {
  const locale = useLocaleStore.getState().locale
  return ((locale === 'en' ? enDict : zhDict) as Record<string, string>)[key] ?? (zhDict as Record<string, string>)[key] ?? key
}
const LIGHTRAG_MODES = [
  { value: 'naive', label: tr('rag.naive') },
  { value: 'local', label: tr('rag.local') },
  { value: 'global', label: tr('rag.global') },
  { value: 'hybrid', label: tr('rag.hybridMode') },
  { value: 'mix', label: tr('rag.mix') },
]

export default function RagPlayground() {
  const { t } = useT()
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
          {t('rag.buildLoad')}
        </Button>
        <PopconfirmRebuild onConfirm={() => wrap(rebuild)} />
        <Typography.Text type="secondary">
          {t('rag.embeddingNote')}
        </Typography.Text>
      </Space>
      <Table
        rowKey="name"
        size="small"
        pagination={false}
        dataSource={indexes}
        columns={[
          { title: t('kh.col.index'), dataIndex: 'name' },
          { title: 'Embedder', dataIndex: 'embedder', render: (v: string) => <Tag color={v.startsWith('hashing') ? 'orange' : 'green'}>{v}</Tag> },
          { title: t('rag.col.chunkCount'), dataIndex: 'chunk_count', width: 100 },
          { title: t('kh.col.buildTime'), dataIndex: 'build_ms', width: 100, render: (v: number) => `${v}ms` },
        ]}
        locale={{ emptyText: <Empty description={t('rag.emptyNative')} /> }}
      />
      <Card size="small" type="inner" title={<Space><ApartmentOutlined />{t('kh.graphPanel')}</Space>}>
        <Space wrap style={{ marginBottom: 12 }}>
          <Input style={{ width: 200 }} value={graphName} onChange={(e) => setGraphName(e.target.value)} addonBefore={t('rag.indexName')} />
          <Popconfirm title={t('rag.rebuildGraphConfirm')} onConfirm={rebuildGraph}>
            <Button icon={<DatabaseOutlined />} loading={busy}>
              {t('rag.buildGraph')}
            </Button>
          </Popconfirm>
        </Space>
        <Table
          rowKey="name"
          size="small"
          pagination={false}
          dataSource={graphIndexes}
          columns={[
            { title: t('kh.col.index'), dataIndex: 'name' },
            {
              title: t('kh.col.status'),
              dataIndex: 'status',
              width: 90,
              render: (s: GraphIndexInfo['status']) => (
                <Tag color={s === 'ready' ? 'green' : s === 'failed' ? 'red' : s === 'building' ? 'blue' : 'default'}>{s}</Tag>
              ),
            },
            { title: t('rag.col.generation'), dataIndex: 'generation', width: 60 },
            { title: t('rag.col.docCount2'), dataIndex: 'doc_count', width: 70 },
            {
              title: t('rag.col.docDetail'),
              dataIndex: 'documents',
              width: 200,
              render: (d: GraphIndexInfo['documents']) =>
                d ? Object.entries(d).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>) : '—',
            },
            { title: 'Embedder', dataIndex: 'embedder', width: 110, render: (v: string | null) => v ?? '—' },
            { title: t('rag.col.dim'), dataIndex: 'embedding_dim', width: 70, render: (v: number | null) => v ?? '—' },
            { title: t('rag.latency'), dataIndex: 'build_ms', width: 90, render: (v: number | null) => (v != null ? `${v}ms` : '—') },
            {
              title: t('llm.col.error'),
              dataIndex: 'error',
              ellipsis: true,
              render: (v: string | null) => (v ? <Typography.Text type="danger" style={{ fontSize: 12 }}>{v}</Typography.Text> : '—'),
            },
          ]}
          locale={{ emptyText: <Empty description={t('rag.manualBuildHint')} /> }}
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
          placeholder={t('rag.queryPh')}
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
              {t('rag.llmRewrite')}
            </Checkbox>
            <Select value={rerankMode} onChange={setRerankMode} style={{ width: 130 }} options={[
              { value: 'on', label: t('rag.deterministic') },
              { value: 'api', label: t('rag.apiRerank') },
              { value: 'off', label: t('rag.noRerank') },
            ]} />
          </>
        )}
        <Button type="primary" icon={<SearchOutlined />} loading={busy} onClick={search}>
          {t('rag.search')}
        </Button>
      </Space>
      {unified && (
        <>
          <Space size={24} wrap>
            <Statistic title={t('rag.engine')} value={unified.provider} />
            <Statistic title={t('rag.mode')} value={unified.mode} />
            <Statistic title={t('rag.hits')} value={unified.hits.length} />
            <Statistic title={t('rag.latency')} value={`${unified.latency_ms}ms`} />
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
              { title: t('rag.col.source'), dataIndex: 'source', width: 180, render: (v: string | null) => v ?? '—' },
              ...(unified.provider === 'native'
                ? ([
                    { title: 'chunk_id', dataIndex: 'chunk_id', width: 80 },
                    {
                      title: t('rag.col.score'),
                      dataIndex: 'score',
                      width: 90,
                      render: (v: number | null) => (v != null ? v.toFixed(4) : '—'),
                    },
                    {
                      title: t('rag.col.rawScores'),
                      dataIndex: 'rank_scores',
                      width: 180,
                      render: (rs: Record<string, number>) =>
                        Object.entries(rs).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>),
                    },
                  ] as const)
                : [
                    {
                      title: t('rag.col.ref'),
                      dataIndex: 'reference_id',
                      width: 70,
                      render: (v: string | null) => v ?? '—',
                    },
                  ]),
              { title: t('rag.col.content'), dataIndex: 'content', ellipsis: true },
            ]}
          />
          {unified.entities && unified.entities.length > 0 && (
            <Card size="small" type="inner" title={t('rag.entities', { n: unified.entities.length })}>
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
            <Card size="small" type="inner" title={t('rag.relations', { n: unified.relations.length })}>
              <Table
                rowKey={(_, i) => String(i)}
                size="small"
                pagination={false}
                dataSource={unified.relations}
                columns={[
                  { title: t('rag.col.src'), dataIndex: 'src_id', width: 140 },
                  { title: '→', width: 30, render: () => '→' },
                  { title: t('rag.col.tgt'), dataIndex: 'tgt_id', width: 140 },
                  { title: t('rag.col.keywords'), dataIndex: 'keywords', width: 160 },
                  { title: t('rag.col.desc'), dataIndex: 'description', ellipsis: true },
                ]}
              />
            </Card>
          )}
          {unified.context && (
            <Card size="small" type="inner" title={t('rag.contextTitle')}>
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
        <Input style={{ width: 420 }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t('rag.comparePh')} />
        <Button onClick={doCompare} loading={busy} disabled={!query}>
          {t('rag.compare3')}
        </Button>
        <Button type="primary" onClick={doUnifiedCompare} loading={busy} disabled={!query}>
          {t('rag.compare8')}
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
              { title: t('rag.mode'), dataIndex: 'mode', render: (m: string) => <Tag color={m === 'hybrid' ? 'blue' : 'default'}>{m}</Tag> },
              { title: t('rag.hits'), dataIndex: 'hits', render: (hits: RagHit[]) => hits.length },
              {
                title: t('rag.topHits'),
                dataIndex: 'hits',
                render: (hits: RagHit[]) => hits.map((h) => <Tag key={h.chunk_id}>{h.chunk_id}</Tag>),
              },
            ]}
          />
          <Card size="small" title={t('rag.overlap')}>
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
              title: t('rag.col.plan'),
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
              title: t('kh.col.status'),
              render: (_, [, v]) =>
                v.warnings.length > 0 ? (
                  <Typography.Text type="warning" style={{ fontSize: 12 }}>
                    {v.warnings[0].slice(0, 60)}
                  </Typography.Text>
                ) : (
                  <Tag color="green">ok</Tag>
                ),
            },
            { title: t('rag.col.hitCount'), render: (_, [, v]) => v.hits.length, width: 80 },
            { title: t('rag.latency'), render: (_, [, v]) => `${v.latency_ms}ms`, width: 90 },
            {
              title: t('rag.topSummary'),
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
        <Card size="small" title={t('rag.nativeOverlap')}>
          {Object.entries(unifiedCompare.native_overlap).map(([k, v]) => (
            <Tag key={k}>
              {k}: {v}
            </Tag>
          ))}
        </Card>
      )}
      {unifiedCompare && (
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }}>
          {t('rag.compareNote')}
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
          { key: 'index', label: t('rag.tab.index'), children: indexTab },
          { key: 'search', label: t('rag.tab.search'), children: searchTab },
          { key: 'compare', label: t('rag.tab.compare'), children: compareTab },
        ]}
      />
    </Space>
  )
}

function PopconfirmRebuild({ onConfirm }: { onConfirm: () => void }) {
  const { t } = useT()
  return (
    <Popconfirm title={t('rag.rebuildConfirm')} onConfirm={onConfirm}>
      <Button icon={<DatabaseOutlined />} danger>
        {t('rag.forceRebuild')}
      </Button>
    </Popconfirm>
  )
}
