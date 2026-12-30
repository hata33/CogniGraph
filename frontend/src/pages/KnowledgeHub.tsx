import { ApartmentOutlined, DeleteOutlined, FileTextOutlined, InboxOutlined, ReloadOutlined } from '@ant-design/icons'
import {
  Alert,
  App,
  Button,
  Card,
  Drawer,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Row,
  Segmented,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  theme,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useCallback, useEffect, useMemo, useState } from 'react'

import { api, errorText, ragApi, type GraphData } from '../api/client'
import GraphCanvas from '../components/GraphCanvas'
import PageHeader from '../components/PageHeader'
import StatTile from '../components/StatTile'
import StatusBadge from '../components/StatusBadge'
import { useT } from '../i18n'
import type { DocDetail, DocSummary, GraphIndexInfo } from '../types'

const STATUS_LABEL: Record<string, string> = {
  uploaded: '已上传',
  parsed: '已解析',
  chunked: '已切分',
  indexed: '已打标',
  failed: '失败',
}

/** 未进入 indexed 的状态统一视为“处理中” */
const PENDING_STATUSES = new Set(['uploaded', 'parsed', 'chunked'])

const ACCEPT = '.pdf,.docx,.xlsx,.md,.txt'

interface StatusCounts {
  total: number
  pending: number
  failed: number
}

export default function KnowledgeHub() {
  const { t } = useT()
  const { message } = App.useApp()
  const {
    token: { colorBorder, colorTextTertiary, colorFillQuaternary, colorBorderSecondary },
  } = theme.useToken()
  const [docs, setDocs] = useState<DocSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [detail, setDetail] = useState<DocDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [textOpen, setTextOpen] = useState(false)
  const [textName, setTextName] = useState('')
  const [textContent, setTextContent] = useState('')
  const [filter, setFilter] = useState<'all' | 'failed'>('all')
  const [counts, setCounts] = useState<StatusCounts | null>(null)
  // V0.8 双索引：上传时选择索引策略；图谱索引状态面板
  const [indexMode, setIndexMode] = useState<'native' | 'lightrag' | 'dual'>('native')
  const [graphIndexes, setGraphIndexes] = useState<GraphIndexInfo[]>([])
  // 图谱可视化：选中的 ready 索引 + 局部展开 label + 拉到的子网数据
  const readyIndexes = useMemo(() => graphIndexes.filter((r) => r.status === 'ready'), [graphIndexes])
  const [vizIndex, setVizIndex] = useState('')
  const [vizLabel, setVizLabel] = useState('')
  const [vizData, setVizData] = useState<GraphData | null>(null)
  const [vizLoading, setVizLoading] = useState(false)
  const [vizError, setVizError] = useState<string | null>(null)

  useEffect(() => {
    if (!vizIndex && readyIndexes.length > 0) setVizIndex(readyIndexes[0].name)
  }, [readyIndexes, vizIndex])

  useEffect(() => {
    if (!vizIndex) return
    let cancelled = false
    setVizLoading(true)
    setVizError(null)
    ragApi
      .graphData(vizIndex, vizLabel ? { label: vizLabel } : undefined)
      .then((d) => {
        if (!cancelled) setVizData(d)
      })
      .catch((e) => {
        if (!cancelled) setVizError(errorText(e))
      })
      .finally(() => {
        if (!cancelled) setVizLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [vizIndex, vizLabel])

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const { documents } = await api.documents(filter === 'failed' ? { status: 'failed' } : undefined)
      setDocs(documents)
      // 状态计数只在全量拉取时更新（failed 过滤下 counts 保留上次全量值）
      if (filter === 'all') {
        setCounts({
          total: documents.length,
          pending: documents.filter((d) => PENDING_STATUSES.has(d.status)).length,
          failed: documents.filter((d) => d.status === 'failed').length,
        })
      }
      setGraphIndexes((await ragApi.graphIndexes()).indexes)
      setError(null)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setLoading(false)
    }
  }, [filter])

  useEffect(() => {
    void load()
  }, [load])

  const openDetail = useCallback(
    async (id: number) => {
      setDetailLoading(true)
      try {
        setDetail(await api.document(id))
      } catch (e) {
        message.error(errorText(e))
      } finally {
        setDetailLoading(false)
      }
    },
    [message],
  )

  const remove = useCallback(
    async (id: number) => {
      try {
        await api.deleteDocument(id)
        message.success(t('kh.deleted'))
        await load()
      } catch (e) {
        message.error(errorText(e))
      }
    },
    [load, message],
  )

  const columns: ColumnsType<DocSummary> = useMemo(
    () => [
      { title: 'ID', dataIndex: 'id', width: 64 },
      { title: t('kh.col.file'), dataIndex: 'filename', render: (v: string, r) => r.title || v, ellipsis: true },
      { title: t('kh.col.type'), dataIndex: 'file_type', width: 80 },
      {
        title: t('kh.col.status'),
        dataIndex: 'status',
        width: 110,
        render: (s: string) => <StatusBadge status={s} text={STATUS_LABEL[s] ?? s} />,
      },
      { title: t('kh.col.category'), dataIndex: 'category', width: 150, render: (v: string | null) => v ?? '—' },
      {
        title: t('kh.col.tags'),
        dataIndex: 'tags',
        render: (tags: string[]) => (tags?.length ? tags.map((tg) => <Tag key={tg}>{tg}</Tag>) : '—'),
      },
      { title: t('kh.col.chunks'), dataIndex: 'chunk_count', width: 72 },
      { title: t('kh.col.chars'), dataIndex: 'char_count', width: 96 },
      {
        title: t('kh.col.actions'),
        key: 'actions',
        width: 150,
        render: (_: unknown, r) => (
          <Space>
            <Button size="small" icon={<FileTextOutlined />} onClick={() => void openDetail(r.id)}>
              {t('kh.view')}
            </Button>
            <Popconfirm title={t('kh.deleteConfirm')} onConfirm={() => void remove(r.id)}>
              <Button size="small" danger icon={<DeleteOutlined />} />
            </Popconfirm>
          </Space>
        ),
      },
    ],
    [openDetail, remove, t],
  )

  const upload = async (file: File) => {
    try {
      const doc = await api.uploadFile(file, indexMode)
      if (doc.status === 'failed') message.warning(t('kh.parseFailed', { err: doc.error ?? '' }))
      else {
        message.success(t('kh.ingested', { name: doc.filename }))
        if (indexMode !== 'native') message.info(t('kh.graphBuilding'))
      }
      await load()
    } catch (e) {
      message.error(errorText(e))
    }
  }

  const submitText = async () => {
    if (!textName.trim() || !textContent.trim()) return
    try {
      const doc = await api.uploadText(textName.trim(), textContent, 'window', indexMode)
      message.success(t('kh.ingested', { name: doc.filename }))
      setTextOpen(false)
      setTextName('')
      setTextContent('')
      await load()
    } catch (e) {
      message.error(errorText(e))
    }
  }

  const retryGraphBuild = async (name: string) => {
    try {
      const r = await ragApi.graphBuild(name)
      message.info(t('kh.graphBuildMsg', { status: r.status, built: r.built ?? '', failed: r.failed ?? '' }))
      await load()
    } catch (e) {
      message.error(errorText(e))
    }
  }

  const filterChips: { key: 'all' | 'failed'; label: string; count: number }[] = [
    { key: 'all', label: t('kh.filter.all'), count: counts?.total ?? docs.length },
    {
      key: 'failed',
      label: t('kh.filter.failed'),
      count: counts?.failed ?? docs.filter((d) => d.status === 'failed').length,
    },
  ]

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <PageHeader
        title={t('menu.knowledge')}
        description={t('kh.desc')}
        extra={
          <Button onClick={() => setTextOpen(true)}>{t('kh.pasteText')}</Button>
        }
      />

      {error && <Alert type="error" showIcon message={error} />}

      {counts && (
        <Row gutter={16}>
          <div style={{ flex: 1, minWidth: 160 }}>
            <StatTile label={t('kh.stat.total')} value={counts.total} />
          </div>
          <div style={{ flex: 1, minWidth: 160 }}>
            <StatTile label={t('kh.stat.pending')} value={counts.pending} tone={counts.pending > 0 ? 'warning' : 'default'} />
          </div>
          <div style={{ flex: 1, minWidth: 160 }}>
            <StatTile label={t('kh.stat.failed')} value={counts.failed} tone={counts.failed > 0 ? 'error' : 'default'} />
          </div>
        </Row>
      )}

      {/* 状态计数筛选 chips：接入既有 all/failed 过滤 */}
      <Space size={8} wrap>
        {filterChips.map((c) => (
          <Tag.CheckableTag
            key={c.key}
            checked={filter === c.key}
            onChange={(checked) => checked && setFilter(c.key)}
            style={
              filter === c.key
                ? undefined
                : { border: `1px solid ${colorBorderSecondary}`, color: colorTextTertiary }
            }
          >
            {c.label}
            <span style={{ marginLeft: 6, fontWeight: 600 }}>{c.count}</span>
          </Tag.CheckableTag>
        ))}
      </Space>

      <Card size="small" title={<Space><ApartmentOutlined />{t('kh.graphPanel')}</Space>}
        extra={
          <Button size="small" icon={<ReloadOutlined />} onClick={() => void load()}>
            {t('common.refresh')}
          </Button>
        }
      >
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
            { title: t('kh.col.docCount'), dataIndex: 'doc_count', width: 80 },
            {
              title: t('rag.col.docDetail'),
              dataIndex: 'documents',
              width: 220,
              render: (d: GraphIndexInfo['documents']) =>
                d ? Object.entries(d).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>) : '—',
            },
            {
              title: t('kh.col.buildTime'),
              dataIndex: 'build_ms',
              width: 100,
              render: (v: number | null) => (v != null ? `${(v / 1000).toFixed(1)}s` : '—'),
            },
            {
              title: t('kh.col.lastDone'),
              dataIndex: 'build_finished_at',
              width: 170,
              render: (v: string | null) => (v ? new Date(v).toLocaleString() : '—'),
            },
            {
              title: t('kh.col.actions'),
              width: 110,
              render: (_: unknown, r: GraphIndexInfo) => (
                <Space>
                  {r.status === 'failed' && (
                    <Button size="small" type="link" onClick={() => void retryGraphBuild(r.name)}>
                      {t('kh.retryFailed')}
                    </Button>
                  )}
                  {r.error && (
                    <Typography.Text type="danger" style={{ fontSize: 12 }} title={r.error}>
                      {r.error.slice(0, 40)}
                    </Typography.Text>
                  )}
                </Space>
              ),
            },
          ]}
          locale={{ emptyText: <Empty description={t('kh.emptyGraph')} /> }}
        />
        {readyIndexes.length > 0 && (
          <div style={{ marginTop: 16 }}>
            <div style={{ marginBottom: 8, display: 'flex', alignItems: 'center', gap: 8 }}>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {t('kh.viz.index')}
              </Typography.Text>
              <Select
                size="small"
                style={{ minWidth: 160 }}
                value={vizIndex || undefined}
                onChange={(v) => {
                  setVizIndex(v)
                  setVizLabel('')
                }}
                options={readyIndexes.map((r) => ({ value: r.name, label: r.name }))}
              />
            </div>
            <GraphCanvas
              data={vizData}
              loading={vizLoading}
              error={vizError}
              height={520}
              onLabelSearch={(label) => setVizLabel(label)}
            />
          </div>
        )}
      </Card>

      <Table<DocSummary>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={docs}
        columns={columns}
        locale={{ emptyText: <Empty description={t('kh.emptyDocs')} /> }}
        pagination={{ pageSize: 20, showTotal: (n) => `${n}` }}
      />

      <Drawer
        title={detail?.title || detail?.filename}
        width={640}
        open={detail !== null}
        loading={detailLoading}
        onClose={() => setDetail(null)}
      >
        {detail?.status === 'failed' && (
          <Alert type="error" showIcon message={detail.error} style={{ marginBottom: 12 }} />
        )}
        {detail && (
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Typography.Text type="secondary">
              {t('kh.detail.meta', {
                chunks: detail.chunks.length,
                chars: detail.char_count,
                pages: detail.page_count ? t('kh.detail.pageCount', { n: String(detail.page_count) }) : t('kh.detail.noPages'),
              })}
            </Typography.Text>
            {detail.chunks.map((c) => (
              <div
                key={c.seq}
                style={{ background: colorFillQuaternary, border: `1px solid ${colorBorderSecondary}`, borderRadius: 8, padding: 12 }}
              >
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  #{c.seq}
                  {c.page_start
                    ? ` · ${c.page_end !== c.page_start ? t('kh.detail.pageRange', { from: String(c.page_start), to: String(c.page_end) }) : t('kh.detail.pageOne', { n: String(c.page_start) })}`
                    : ''}
                </Typography.Text>
                <Typography.Paragraph style={{ margin: '4px 0 0', whiteSpace: 'pre-wrap' }}>
                  {c.content}
                </Typography.Paragraph>
              </div>
            ))}
          </Space>
        )}
      </Drawer>

      <Modal
        title={t('kh.pasteTitle')}
        open={textOpen}
        onOk={submitText}
        okText={t('kh.ingest')}
        onCancel={() => setTextOpen(false)}
        width={520}
      >
        <Space orientation="vertical" size={8} style={{ width: '100%' }}>
          <Input
            placeholder={t('kh.filenamePh')}
            value={textName}
            onChange={(e) => setTextName(e.target.value)}
          />
          <Input.TextArea
            rows={8}
            placeholder={t('kh.pastePh')}
            value={textContent}
            onChange={(e) => setTextContent(e.target.value)}
            style={{ fontSize: 13 }}
          />
        </Space>
      </Modal>

      {/* 上传区：拖拽 + 选择文件 + 索引策略 */}
      <Card
        size="small"
        title={t('kh.uploadTitle')}
        style={{ borderColor: colorBorderSecondary }}
      >
        <div
          style={{
            border: `1px dashed ${colorBorder}`,
            borderRadius: 8,
            padding: 16,
            textAlign: 'center',
          }}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault()
            const f = e.dataTransfer.files[0]
            if (f) void upload(f)
          }}
        >
          <InboxOutlined style={{ fontSize: 28, color: colorTextTertiary }} />
          <p style={{ margin: '8px 0' }}>{t('kh.dropHint')}</p>
          <input
            type="file"
            accept={ACCEPT}
            style={{ display: 'none' }}
            id="doc-file"
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) void upload(f)
              e.target.value = ''
            }}
          />
          <label htmlFor="doc-file">
            <Button size="small">{t('kh.pickFile')}</Button>
          </label>
          <Typography.Text type="secondary" style={{ display: 'block', marginTop: 8, fontSize: 12 }}>
            {t('kh.fileTypes')}
          </Typography.Text>
          <Space style={{ marginTop: 12 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('kh.indexStrategy')}：</Typography.Text>
            <Segmented
              size="small"
              value={indexMode}
              onChange={(v) => setIndexMode(v as 'native' | 'lightrag' | 'dual')}
              options={[
                { label: t('kh.nativeOnly'), value: 'native' },
                { label: t('kh.lightragOnly'), value: 'lightrag' },
                { label: t('kh.dual'), value: 'dual' },
              ]}
            />
          </Space>
        </div>
      </Card>
    </Space>
  )
}
