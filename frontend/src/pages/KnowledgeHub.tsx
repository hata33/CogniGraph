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
  Segmented,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useCallback, useEffect, useMemo, useState } from 'react'

import { api, errorText, ragApi } from '../api/client'
import { useT } from '../i18n'
import type { DocDetail, DocSummary, GraphIndexInfo } from '../types'

const STATUS_COLOR: Record<string, string> = {
  uploaded: 'default',
  parsed: 'blue',
  chunked: 'geekblue',
  indexed: 'green',
  failed: 'red',
}
const STATUS_LABEL: Record<string, string> = {
  uploaded: '已上传', // 状态映射表组件内双语见下
  parsed: '已解析',
  chunked: '已切分',
  indexed: '已打标',
  failed: '失败',
}

const ACCEPT = '.pdf,.docx,.xlsx,.md,.txt'

export default function KnowledgeHub() {
  const { t } = useT()
  const { message } = App.useApp()
  const [docs, setDocs] = useState<DocSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [detail, setDetail] = useState<DocDetail | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [textOpen, setTextOpen] = useState(false)
  const [textName, setTextName] = useState('')
  const [textContent, setTextContent] = useState('')
  const [filter, setFilter] = useState<'all' | 'failed'>('all')
  // V0.8 双索引：上传时选择索引策略；图谱索引状态面板
  const [indexMode, setIndexMode] = useState<'native' | 'lightrag' | 'dual'>('native')
  const [graphIndexes, setGraphIndexes] = useState<GraphIndexInfo[]>([])

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const { documents } = await api.documents(filter === 'failed' ? { status: 'failed' } : undefined)
      setDocs(documents)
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
        width: 100,
        render: (s: string) => <Tag color={STATUS_COLOR[s]}>{STATUS_LABEL[s] ?? s}</Tag>,
      },
      { title: t('kh.col.category'), dataIndex: 'category', width: 150, render: (v: string | null) => v ?? '—' },
      {
        title: t('kh.col.tags'),
        dataIndex: 'tags',
        render: (tags: string[]) => (tags?.length ? tags.map((t) => <Tag key={t}>{t}</Tag>) : '—'),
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

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('menu.knowledge')}
        </Typography.Title>
        <Space>
          <Segmented
            value={filter}
            options={[
              { label: t('dbg.allStatuses'), value: 'all' },
              { label: t('dbg.failed'), value: 'failed' },
            ]}
            onChange={(v) => setFilter(v as 'all' | 'failed')}
          />
          <Button onClick={() => setTextOpen(true)}>{t('kh.pasteText')}</Button>
        </Space>
      </div>

      {error && <Alert type="error" showIcon message={error} />}

      <div
        style={{ border: '1px dashed #d9d9d9', borderRadius: 8, padding: 24, textAlign: 'center' }}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault()
          const f = e.dataTransfer.files[0]
          if (f) void upload(f)
        }}
      >
        <InboxOutlined style={{ fontSize: 36, color: '#8c8c8c' }} />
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
          <Button>{t('kh.pickFile')}</Button>
        </label>
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
          {t('kh.fileTypes')}
        </Typography.Text>
        <Space style={{ marginTop: 12 }}>
          <Typography.Text type="secondary">{t('kh.indexStrategy')}：</Typography.Text>
          <Segmented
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
              width: 90,
              render: (s: GraphIndexInfo['status']) => (
                <Tag color={s === 'ready' ? 'green' : s === 'failed' ? 'red' : s === 'building' ? 'blue' : 'default'}>{s}</Tag>
              ),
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
          locale={{ emptyText: <Empty description="No graph index yet — pick LightRAG / dual on upload, or build one in RAG Playground" /> }}
        />
      </Card>

      <Table<DocSummary>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={docs}
        columns={columns}
        locale={{ emptyText: <Empty description="No documents yet" /> }
        }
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
              {detail.chunks.length} 个分块 · {detail.char_count} 字符 ·{' '}
              {detail.page_count ? `${detail.page_count} 页` : '无页码'}
            </Typography.Text>
            {detail.chunks.map((c) => (
              <div key={c.seq} style={{ background: '#fafafa', borderRadius: 6, padding: 12 }}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  #{c.seq}
                  {c.page_start
                    ? ` · 第 ${c.page_start}${c.page_end !== c.page_start ? `–${c.page_end}` : ''} 页`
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
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Input
            placeholder={t('kh.filenamePh')}
            value={textName}
            onChange={(e) => setTextName(e.target.value)}
          />
          <Input.TextArea
            rows={10}
            placeholder={t('kh.pastePh')}
            value={textContent}
            onChange={(e) => setTextContent(e.target.value)}
          />
        </Space>
      </Modal>
    </Space>
  )
}
