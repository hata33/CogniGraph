import { Alert, Button, Card, Descriptions, Input, Select, Space, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { api, errorText } from '../api/client'
import PageHeader from '../components/PageHeader'
import SettingsSideCard from '../components/SettingsSideCard'
import StatusBadge from '../components/StatusBadge'
import { useT } from '../i18n'
import { useAppStore } from '../stores/useAppStore'
import type { ChatResult, LLMLog } from '../types'

const TASKS = ['chat', 'classification', 'rewrite', 'extraction', 'reasoning', 'planning']

export default function ModelPlayground() {
  const { t } = useT()
  const models = useAppStore((s) => s.models)
  const [task, setTask] = useState('chat')
  const [model, setModel] = useState<string | undefined>()
  const [prompt, setPrompt] = useState('用一句话说明资产负债率的含义。')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<ChatResult | null>(null)
  const [chain, setChain] = useState<string[] | null>(null)
  const [logs, setLogs] = useState<LLMLog[]>([])
  const [error, setError] = useState<string | null>(null)

  const available = models.filter((m) => m.available)

  const previewRoute = async (t = task, m = model) => {
    try {
      setChain((await api.route(t, m)).chain)
    } catch (e) {
      setError(errorText(e))
    }
  }

  const send = async () => {
    setBusy(true)
    setError(null)
    try {
      await previewRoute()
      setResult(await api.chat({ messages: [{ role: 'user', content: prompt }], task, model }))
      // 调用返回时日志已落库
      setLogs((await api.logs(20)).logs)
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(false)
    }
  }

  const fallbackChain = chain && (
    <Space wrap size={4}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('llm.fallbackChain')}</Typography.Text>
      {chain.length ? chain.map((m, i) => (
        <Tag key={m} color={i === 0 ? 'blue' : 'default'}>
          {i + 1}. {m}
        </Tag>
      )) : <Typography.Text type="warning">{t('llm.noModels')}</Typography.Text>}
    </Space>
  )

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <PageHeader title={t('llm.title')} description={t('llm.desc')} />

      {available.length === 0 && (
        <Alert
          type="info"
          showIcon
          message={t('llm.noModels')}
          description={t('llm.noModels.desc')}
        />
      )}
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}

      <div style={{ display: 'flex', gap: 16, alignItems: 'stretch' }}>
        <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 16 }}>
          <Card size="small" title={t('llm.registry')}>
            <Table
              rowKey="name"
              size="small"
              pagination={false}
              dataSource={models}
              columns={[
                { title: t('llm.col.model'), dataIndex: 'name' },
                { title: t('llm.col.provider'), dataIndex: 'provider' },
                { title: t('llm.col.priority'), dataIndex: 'priority', width: 80 },
                {
                  title: t('llm.col.tags'),
                  dataIndex: 'tags',
                  render: (tags: string[]) => tags.map((t) => <Tag key={t}>{t}</Tag>),
                },
                {
                  title: t('llm.col.status'),
                  dataIndex: 'available',
                  width: 110,
                  render: (v: boolean) => <StatusBadge status={v ? 'available' : 'noKey'} text={v ? t('llm.available') : t('llm.noKey')} />,
                },
              ]}
            />
          </Card>

          {result && (
            <Card size="small" title={t('llm.result')}>
              <Space orientation="vertical" size={8} style={{ width: '100%' }}>
                <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{result.content}</Typography.Paragraph>
                <Descriptions
                  size="small"
                  column={4}
                  items={[
                    { key: 'm', label: t('llm.actualModel'), children: result.model },
                    { key: 'p', label: t('llm.col.provider'), children: result.provider },
                    { key: 't', label: t('llm.tokens'), children: `${result.prompt_tokens} + ${result.completion_tokens}` },
                    { key: 'l', label: t('llm.col.latency'), children: `${result.latency_ms} ms` },
                  ]}
                />
                {result.attempts.length > 0 && (
                  <Alert
                    type="warning"
                    showIcon
                    message={t('llm.degraded')}
                    description={result.attempts.map((a) => `${a.model}: ${a.error} (${a.ms}ms)`).join('；')}
                  />
                )}
              </Space>
            </Card>
          )}

          <Card size="small" title={t('llm.recent')}>
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={logs}
              columns={[
                { title: 'ID', dataIndex: 'id', width: 64 },
                { title: t('llm.task'), dataIndex: 'task' },
                { title: t('llm.col.model'), dataIndex: 'served_model', render: (v: string | null) => v ?? '—' },
                {
                  title: t('llm.col.status'),
                  dataIndex: 'status',
                  width: 110,
                  render: (s: string) => <StatusBadge status={s} />,
                },
                { title: t('llm.tokens'), width: 100, render: (_: unknown, r: LLMLog) => `${r.prompt_tokens} + ${r.completion_tokens}` },
                { title: t('llm.col.latency'), dataIndex: 'latency_ms', width: 90, render: (v: number) => `${v} ms` },
                { title: t('llm.col.error'), dataIndex: 'error', ellipsis: true, render: (v: string | null) => v ?? '—' },
              ]}
            />
          </Card>
        </div>

        <SettingsSideCard title={t('llm.test')}>
          <Space orientation="vertical" size={12} style={{ width: '100%' }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('llm.task')}</Typography.Text>
            <Select
              value={task}
              onChange={setTask}
              style={{ width: '100%' }}
              options={TASKS.map((t) => ({ value: t, label: t }))}
            />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('llm.pickModel')}</Typography.Text>
            <Select
              allowClear
              placeholder={t('llm.autoRoute')}
              value={model}
              onChange={setModel}
              style={{ width: '100%' }}
              options={models.map((m) => ({ value: m.name, label: m.name, disabled: !m.available }))}
            />
            <Button block onClick={() => previewRoute()}>{t('llm.previewRoute')}</Button>
            {fallbackChain}
            <Input.TextArea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            <Button type="primary" block loading={busy} disabled={!available.length} onClick={send}>
              {t('llm.send')}
            </Button>
          </Space>
        </SettingsSideCard>
      </div>
    </Space>
  )
}
