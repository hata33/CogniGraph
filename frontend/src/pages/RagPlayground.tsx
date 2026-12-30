/**
 * RAG Playground（检索实验工作台）
 *
 * V0.8：统一检索协议——Native（bm25/vector/hybrid）与 LightRAG（naive/local/global/hybrid/mix）
 * 同一界面切换；多方案并排对照（八方案）；LightRAG 实体/关系展示；图谱索引生命周期管理。
 * 布局：左主列（对话式检索 + 结果），右侧 280px 检索设置侧卡（SettingsSideCard）。
 */

import {
  ApartmentOutlined,
  DatabaseOutlined,
  ReloadOutlined,
  SearchOutlined,
  UndoOutlined,
} from '@ant-design/icons'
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
  Row,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  theme,
} from 'antd'
import { useCallback, useEffect, useState } from 'react'

import { errorText, ragApi } from '../api/client'
import { EntityTag, GraphLegendCard } from '../components/EntityTag'
import GraphCanvas from '../components/GraphCanvas'
import PageHeader from '../components/PageHeader'
import SettingsSideCard from '../components/SettingsSideCard'
import StatTile from '../components/StatTile'
import StatusBadge from '../components/StatusBadge'
import { useT } from '../i18n'
import { useLocaleStore } from '../i18n/locale'
import { zh as zhDict } from '../i18n/zh'
import { en as enDict } from '../i18n/en'
import type { GraphIndexInfo, RagCompareResult, RagHit, UnifiedCompareResult, UnifiedSearchResult } from '../types'

const NATIVE_MODES = ['bm25', 'vector', 'hybrid']
const DEFAULT_MODE: Record<'native' | 'lightrag', string> = { native: 'hybrid', lightrag: 'local' }
const DEFAULT_TOP_K = 5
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
  const {
    token: {
      colorPrimary,
      colorTextLightSolid,
      colorBgLayout,
      colorBorderSecondary,
      colorWarning,
      borderRadiusLG,
    },
  } = theme.useToken()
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
  const [topK, setTopK] = useState(DEFAULT_TOP_K)
  const [unified, setUnified] = useState<UnifiedSearchResult | null>(null)
  const [compare, setCompare] = useState<RagCompareResult | null>(null)
  const [unifiedCompare, setUnifiedCompare] = useState<UnifiedCompareResult | null>(null)
  const [activeTab, setActiveTab] = useState('search')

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

  const nonDefaultMode = mode !== DEFAULT_MODE[provider]

  const entityTypeCounts = () => {
    const counts: Record<string, number> = {}
    unified?.entities?.forEach((e) => {
      if (e.entity_type) counts[e.entity_type] = (counts[e.entity_type] ?? 0) + 1
    })
    return counts
  }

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
              width: 100,
              render: (s: GraphIndexInfo['status']) => <StatusBadge status={s} />,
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
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      {/* 查询输入 */}
      <Space.Compact style={{ width: '100%' }}>
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onPressEnter={search}
          placeholder={t('rag.queryPh')}
          size="large"
        />
        <Button type="primary" size="large" icon={<SearchOutlined />} loading={busy} onClick={search}>
          {t('rag.search')}
        </Button>
      </Space.Compact>

      {unified && (
        <>
          <Row gutter={16}>
            <div style={{ flex: 1, minWidth: 140 }}>
              <StatTile label={t('rag.engine')} value={unified.provider} />
            </div>
            <div style={{ flex: 1, minWidth: 140 }}>
              <StatTile label={t('rag.mode')} value={unified.mode} />
            </div>
            <div style={{ flex: 1, minWidth: 140 }}>
              <StatTile label={t('rag.hits')} value={unified.hits.length} />
            </div>
            <div style={{ flex: 1, minWidth: 140 }}>
              <StatTile label={t('rag.latency')} value={unified.latency_ms} suffix="ms" />
            </div>
          </Row>

          {unified.warnings.length > 0 && (
            <Alert type="warning" showIcon message={unified.warnings.join('；')} />
          )}

          {/* 命中片段：卡片流 */}
          <Card size="small" title={t('rag.hitsTitle')}>
            {unified.hits.length === 0 ? (
              <Empty description={t('common.none')} />
            ) : (
              <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                {unified.hits.map((h, i) => (
                  <Card
                    key={i}
                    size="small"
                    title={
                      <Space size={8} wrap>
                        <span style={{ fontWeight: 600 }}>#{i + 1}</span>
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          {h.source ?? h.chunk_id ?? h.reference_id ?? '—'}
                        </Typography.Text>
                        {unified.provider === 'native' && h.score != null && (
                          <Tag>{t('rag.col.score')}: {h.score.toFixed(4)}</Tag>
                        )}
                        {unified.provider === 'native' && h.rank_scores &&
                          Object.entries(h.rank_scores).map(([k, v]) => (
                            <Tag key={k} style={{ fontSize: 12 }}>{k}: {v}</Tag>
                          ))}
                      </Space>
                    }
                  >
                    <Typography.Paragraph style={{ margin: 0, fontSize: 13, whiteSpace: 'pre-wrap' }}>
                      {h.content}
                    </Typography.Paragraph>
                  </Card>
                ))}
              </Space>
            )}
          </Card>

          {unified.entities && unified.entities.length > 0 && (
            <Card size="small" title={t('rag.entities', { n: unified.entities.length })}>
              <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start', flexWrap: 'wrap' }}>
                <Space wrap style={{ flex: 1, minWidth: 240 }}>
                  {unified.entities.map((e, i) => (
                    <EntityTag key={i} type={e.entity_type} name={e.entity_name} />
                  ))}
                </Space>
                <div style={{ width: 240, flexShrink: 0 }}>
                  <GraphLegendCard typeCounts={entityTypeCounts()} legendTitle={t('rag.legendTitle')} />
                </div>
              </div>
            </Card>
          )}
          {unified.relations && unified.relations.length > 0 && (
            <Card size="small" title={t('rag.relations', { n: unified.relations.length })}>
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
          {unified.entities && unified.entities.length > 0 && unified.relations && unified.relations.length > 0 && (
            <Card size="small" title={t('rag.graphView')}>
              <GraphCanvas
                height={300}
                data={{
                  nodes: unified.entities.map((e) => ({
                    id: e.entity_name,
                    labels: [e.entity_name],
                    entity_type: e.entity_type,
                    description: e.description,
                    degree: null,
                  })),
                  edges: unified.relations.map((r, i) => ({
                    id: String(i),
                    source: r.src_id,
                    target: r.tgt_id,
                    description: r.description,
                    keywords: r.keywords,
                    weight: null,
                  })),
                  is_truncated: false,
                }}
              />
            </Card>
          )}
          {unified.context && (
            <Card size="small" title={t('rag.contextTitle')}>
              <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0, fontSize: 12, maxHeight: 240, overflow: 'auto' }}>
                {unified.context}
              </Typography.Paragraph>
            </Card>
          )}
          {unified.provider === 'lightrag' && (
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }}>
              {t('rag.lightragNote')}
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
            <Row gutter={12} wrap>
              {Object.entries(compare.overlap).map(([k, v]) => (
                <div key={k} style={{ minWidth: 150, flex: '0 1 180px' }}>
                  <StatTile label={k} value={v as number} />
                </div>
              ))}
            </Row>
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
                  <StatusBadge status="ok" text="ok" />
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
          <Row gutter={12} wrap>
            {Object.entries(unifiedCompare.native_overlap).map(([k, v]) => (
              <div key={k} style={{ minWidth: 150, flex: '0 1 180px' }}>
                <StatTile label={k} value={v} />
              </div>
            ))}
          </Row>
        </Card>
      )}
      {unifiedCompare && (
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginBottom: 0 }}>
          {t('rag.compareNote')}
        </Typography.Paragraph>
      )}
    </Space>
  )

  // 右侧检索设置侧卡（仅检索 tab 显示）
  const settingsCard = (
    <SettingsSideCard title={t('rag.settings')} width={280}>
      <Space orientation="vertical" size={14} style={{ width: '100%' }}>
        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
            {t('rag.engineLabel')}
          </Typography.Text>
          <Radio.Group
            block
            value={provider}
            onChange={(e) => {
              const p = e.target.value as 'native' | 'lightrag'
              setProvider(p)
              setMode(p === 'native' ? 'hybrid' : 'local')
            }}
            optionType="button"
            buttonStyle="solid"
            options={[
              { value: 'native', label: 'Native RAG' },
              { value: 'lightrag', label: 'LightRAG' },
            ]}
          />
        </div>

        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
            {t('rag.modeLabel')}
          </Typography.Text>
          {provider === 'native' ? (
            <Radio.Group
              value={mode}
              onChange={(e) => setMode(e.target.value)}
              optionType="button"
              style={{ width: '100%' }}
              options={NATIVE_MODES.map((m) => ({ value: m, label: m }))}
            />
          ) : (
            <Select value={mode} onChange={setMode} style={{ width: '100%' }} options={LIGHTRAG_MODES} />
          )}
          {nonDefaultMode && (
            <Typography.Text style={{ fontSize: 12, color: colorWarning, display: 'block', marginTop: 6 }}>
              ⚠ {t('rag.nonDefaultMode')}
            </Typography.Text>
          )}
        </div>

        <div>
          <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
            top_k
          </Typography.Text>
          <InputNumber
            min={1}
            max={20}
            value={topK}
            onChange={(v) => setTopK(v ?? DEFAULT_TOP_K)}
            style={{ width: '100%' }}
            suffix={
              <Tooltip title={t('rag.resetDefault')}>
                <Button
                  type="text"
                  size="small"
                  icon={<UndoOutlined />}
                  onClick={() => setTopK(DEFAULT_TOP_K)}
                />
              </Tooltip>
            }
          />
        </div>

        {provider === 'native' && (
          <>
            <Checkbox checked={rewrite} onChange={(e) => setRewrite(e.target.checked)}>
              {t('rag.rewriteLabel')}
            </Checkbox>
            <div>
              <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block', marginBottom: 6 }}>
                {t('rag.rerankLabel')}
              </Typography.Text>
              <Select
                value={rerankMode}
                onChange={setRerankMode}
                style={{ width: '100%' }}
                options={[
                  { value: 'on', label: t('rag.deterministic') },
                  { value: 'api', label: t('rag.apiRerank') },
                  { value: 'off', label: t('rag.noRerank') },
                ]}
              />
            </div>
          </>
        )}
      </Space>
    </SettingsSideCard>
  )

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <PageHeader
        title="RAG Playground"
        description={t('rag.desc')}
        extra={
          <Button icon={<ReloadOutlined />} onClick={() => void load()}>
            {t('common.refresh')}
          </Button>
        }
      />
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}

      <div style={{ display: 'flex', gap: 16, alignItems: 'stretch' }}>
        {/* 左主列：对话式检索结果区 + 索引/对照 tabs */}
        <div style={{ flex: 1, minWidth: 0 }}>
          {/* 用户查询气泡：检索 tab 时置于结果上方（对话式） */}
          {activeTab === 'search' && unified && (
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 12 }}>
              <div
                style={{
                  background: colorPrimary,
                  color: colorTextLightSolid,
                  borderRadius: borderRadiusLG,
                  borderBottomRightRadius: 4,
                  padding: '8px 14px',
                  maxWidth: '70%',
                  fontSize: 13,
                  wordBreak: 'break-word',
                }}
              >
                {query}
              </div>
            </div>
          )}
          {activeTab === 'search' && unified && (
            <div
              style={{
                background: colorBgLayout,
                border: `1px solid ${colorBorderSecondary}`,
                borderRadius: borderRadiusLG,
                padding: 12,
                marginBottom: 16,
              }}
            >
              {searchTab}
            </div>
          )}
          <Tabs
            activeKey={activeTab}
            onChange={setActiveTab}
            items={[
              { key: 'index', label: t('rag.tab.index'), children: activeTab === 'index' ? indexTab : null },
              { key: 'search', label: t('rag.tab.search'), children: null },
              { key: 'compare', label: t('rag.tab.compare'), children: activeTab === 'compare' ? compareTab : null },
            ]}
          />
        </div>
        {/* 右侧：检索设置（仅检索 tab） */}
        {activeTab === 'search' && settingsCard}
      </div>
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
