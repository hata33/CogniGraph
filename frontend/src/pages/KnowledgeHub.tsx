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
import type { DocDetail, DocSummary, GraphIndexInfo } from '../types'

const STATUS_COLOR: Record<string, string> = {
  uploaded: 'default',
  parsed: 'blue',
  chunked: 'geekblue',
  indexed: 'green',
  failed: 'red',
}
const STATUS_LABEL: Record<string, string> = {
  uploaded: '已上传',
  parsed: '已解析',
  chunked: '已切分',
  indexed: '已打标',
  failed: '失败',
}

const ACCEPT = '.pdf,.docx,.xlsx,.md,.txt'

export default function KnowledgeHub() {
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
        message.success('已删除')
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
      { title: '文件', dataIndex: 'filename', render: (v: string, r) => r.title || v, ellipsis: true },
      { title: '类型', dataIndex: 'file_type', width: 80 },
      {
        title: '状态',
        dataIndex: 'status',
        width: 100,
        render: (s: string) => <Tag color={STATUS_COLOR[s]}>{STATUS_LABEL[s] ?? s}</Tag>,
      },
      { title: '分类', dataIndex: 'category', width: 150, render: (v: string | null) => v ?? '—' },
      {
        title: '标签',
        dataIndex: 'tags',
        render: (tags: string[]) => (tags?.length ? tags.map((t) => <Tag key={t}>{t}</Tag>) : '—'),
      },
      { title: '分块', dataIndex: 'chunk_count', width: 72 },
      { title: '字符', dataIndex: 'char_count', width: 96 },
      {
        title: '操作',
        key: 'actions',
        width: 150,
        render: (_: unknown, r) => (
          <Space>
            <Button size="small" icon={<FileTextOutlined />} onClick={() => void openDetail(r.id)}>
              查看
            </Button>
            <Popconfirm title="确认删除该文档及其分块？" onConfirm={() => void remove(r.id)}>
              <Button size="small" danger icon={<DeleteOutlined />} />
            </Popconfirm>
          </Space>
        ),
      },
    ],
    [openDetail, remove],
  )

  const upload = async (file: File) => {
    try {
      const doc = await api.uploadFile(file, indexMode)
      if (doc.status === 'failed') message.warning(`解析失败：${doc.error}`)
      else {
        message.success(`已入库：${doc.filename}`)
        if (indexMode !== 'native') message.info('图谱索引在后台构建中（可在下方图谱面板查看进度）')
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
      message.success(`已入库：${doc.filename}`)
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
      message.info(`图谱构建：${r.status}${r.built != null ? `（成功 ${r.built}${r.failed ? `，失败 ${r.failed}` : ''}）` : ''}`)
      await load()
    } catch (e) {
      message.error(errorText(e))
    }
  }

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          知识资产中心
        </Typography.Title>
        <Space>
          <Segmented
            value={filter}
            options={[
              { label: '全部', value: 'all' },
              { label: '失败', value: 'failed' },
            ]}
            onChange={(v) => setFilter(v as 'all' | 'failed')}
          />
          <Button onClick={() => setTextOpen(true)}>粘贴文本</Button>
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
        <p style={{ margin: '8px 0' }}>拖拽文件到此处，或点击选择</p>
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
          <Button>选择文件</Button>
        </label>
        <Typography.Text type="secondary" style={{ display: 'block', marginTop: 8 }}>
          支持 PDF / DOCX / XLSX / Markdown / TXT，最大 50MB
        </Typography.Text>
        <Space style={{ marginTop: 12 }}>
          <Typography.Text type="secondary">索引策略：</Typography.Text>
          <Segmented
            value={indexMode}
            onChange={(v) => setIndexMode(v as 'native' | 'lightrag' | 'dual')}
            options={[
              { label: '仅 Native RAG', value: 'native' },
              { label: '仅 LightRAG', value: 'lightrag' },
              { label: '双索引', value: 'dual' },
            ]}
          />
        </Space>
      </div>

      <Card size="small" title={<Space><ApartmentOutlined />图谱索引状态（LightRAG）</Space>}
        extra={
          <Button size="small" icon={<ReloadOutlined />} onClick={() => void load()}>
            刷新
          </Button>
        }
      >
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
            { title: '文档数', dataIndex: 'doc_count', width: 80 },
            {
              title: '文档明细',
              dataIndex: 'documents',
              width: 220,
              render: (d: GraphIndexInfo['documents']) =>
                d ? Object.entries(d).map(([k, v]) => <Tag key={k}>{k}: {v}</Tag>) : '—',
            },
            {
              title: '构建耗时',
              dataIndex: 'build_ms',
              width: 100,
              render: (v: number | null) => (v != null ? `${(v / 1000).toFixed(1)}s` : '—'),
            },
            {
              title: '最后完成',
              dataIndex: 'build_finished_at',
              width: 170,
              render: (v: string | null) => (v ? new Date(v).toLocaleString() : '—'),
            },
            {
              title: '操作',
              width: 110,
              render: (_: unknown, r: GraphIndexInfo) => (
                <Space>
                  {r.status === 'failed' && (
                    <Button size="small" type="link" onClick={() => void retryGraphBuild(r.name)}>
                      重试失败项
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
          locale={{ emptyText: <Empty description="尚无图谱索引——上传时选择 LightRAG / 双索引，或在 RAG Playground 手动构建" /> }}
        />
      </Card>

      <Table<DocSummary>
        rowKey="id"
        size="small"
        loading={loading}
        dataSource={docs}
        columns={columns}
        locale={{ emptyText: <Empty description="暂无文档" /> }
        }
        pagination={{ pageSize: 20, showTotal: (n) => `共 ${n} 篇` }}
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
        title="粘贴文本入库"
        open={textOpen}
        onOk={submitText}
        okText="入库"
        onCancel={() => setTextOpen(false)}
      >
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Input
            placeholder="文档名（不含扩展名则按 .md 保存）"
            value={textName}
            onChange={(e) => setTextName(e.target.value)}
          />
          <Input.TextArea
            rows={10}
            placeholder="粘贴 Markdown 或纯文本"
            value={textContent}
            onChange={(e) => setTextContent(e.target.value)}
          />
        </Space>
      </Modal>
    </Space>
  )
}
