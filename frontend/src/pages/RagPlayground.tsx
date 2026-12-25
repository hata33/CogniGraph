/**
 * RAG Playground（检索实验工作台）
 *
 * 索引管理（构建/统计）→ 检索测试（单查询三种模式 + 上下文引用预览）→ 模式对照（同查询 bm25/vector/hybrid 重叠度）
 */

import { DatabaseOutlined, ReloadOutlined, SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Checkbox, Empty, Input, InputNumber, Popconfirm, Radio, Select, Space, Statistic, Table, Tabs, Tag, Typography } from 'antd'
import { useCallback, useEffect, useState } from 'react'

import { errorText, ragApi } from '../api/client'
import type { RagCompareResult, RagHit, RagSearchResult } from '../types'

export default function RagPlayground() {
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [indexes, setIndexes] = useState<{ name: string; embedder: string; chunk_count: number; build_ms: number }[]>([])
  const [query, setQuery] = useState('资产负债率超过多少算高风险')
  const [mode, setMode] = useState('hybrid')
  const [rewrite, setRewrite] = useState(false)
  const [rerankMode, setRerankMode] = useState<string>('on')
  const [topK, setTopK] = useState(5)
  const [result, setResult] = useState<RagSearchResult | null>(null)
  const [compare, setCompare] = useState<RagCompareResult | null>(null)

  const load = useCallback(async () => {
    try {
      setIndexes((await ragApi.indexes()).indexes)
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
      setResult(await ragApi.search({ query, mode, top_k: topK, rewrite, rerank: rerankMode === 'off' ? false : rerankMode }))
    })

  const doCompare = () =>
    wrap(async () => setCompare(await ragApi.compare({ query, top_k: topK })))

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
    </Space>
  )

  const searchTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Input
          style={{ width: 420 }}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onPressEnter={search}
          placeholder="输入检索问题"
        />
        <Radio.Group value={mode} onChange={(e) => setMode(e.target.value)} optionType="button" options={[
          { value: 'bm25', label: 'BM25' },
          { value: 'vector', label: '向量' },
          { value: 'hybrid', label: 'Hybrid' },
        ]} />
        <span>top_k</span>
        <InputNumber min={1} max={10} value={topK} onChange={(v) => setTopK(v ?? 5)} />
        <Checkbox checked={rewrite} onChange={(e) => setRewrite(e.target.checked)}>
          LLM 改写（多查询）
        </Checkbox>
        <Select value={rerankMode} onChange={setRerankMode} style={{ width: 130 }} options={[
          { value: 'on', label: '确定性重排' },
          { value: 'api', label: 'API 重排' },
          { value: 'off', label: '关闭重排' },
        ]} />
        <Button type="primary" icon={<SearchOutlined />} loading={busy} onClick={search}>
          检索
        </Button>
      </Space>
      {result && (
        <>
          <Space size={24} wrap>
            <Statistic title="命中" value={result.hits.length} />
            <Statistic title="召回候选" value={result.trace.bm25_candidates + result.trace.vector_candidates} />
            <Statistic title="融合后" value={result.trace.fused} />
            <Statistic title="Rerank" value={result.trace.reranked ? '是' : '否'} />
          </Space>
          <Table
            rowKey="chunk_id"
            size="small"
            pagination={false}
            dataSource={result.hits}
            columns={[
              { title: '#', width: 40, render: (_: unknown, __: RagHit, i: number) => i + 1 },
              { title: '文档', dataIndex: 'filename', width: 160 },
              { title: '页', width: 60, render: (_: unknown, r: RagHit) => (r.page_start ? `p.${r.page_start}` : '—') },
              {
                title: '来源',
                width: 140,
                render: (_: unknown, r: RagHit) => r.sources.map((s) => <Tag key={s}>{s}</Tag>),
              },
              { title: '分数', dataIndex: 'score', width: 80 },
              { title: '内容', dataIndex: 'content', ellipsis: true },
            ]}
          />
          {result.context && (
            <Card size="small" type="inner" title="上下文预览（Agent 将收到的带引用文本）">
              <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0, fontSize: 12, maxHeight: 240, overflow: 'auto' }}>
                {result.context}
              </Typography.Paragraph>
            </Card>
          )}
        </>
      )}
    </Space>
  )

  const compareTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Input style={{ width: 420 }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="同一查询跑三种模式" />
        <Button onClick={doCompare} loading={busy} disabled={!query}>
          对照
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
            <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>
              only_vector_in_hybrid 高说明向量路贡献了 BM25 没有的召回——混合的价值所在。
            </Typography.Paragraph>
          </Card>
        </>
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