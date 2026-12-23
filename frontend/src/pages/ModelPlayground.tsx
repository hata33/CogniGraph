import { Alert, Button, Card, Descriptions, Input, Select, Space, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { api, errorText } from '../api/client'
import { useAppStore } from '../stores/useAppStore'
import type { ChatResult, LLMLog } from '../types'

const TASKS = ['chat', 'classification', 'rewrite', 'extraction', 'reasoning', 'planning']

export default function ModelPlayground() {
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

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        LLM Gateway
      </Typography.Title>

      {available.length === 0 && (
        <Alert
          type="info"
          showIcon
          message="没有可用模型"
          description="尚未配置密钥。只能查看路由预览；实际调用需要 DEEPSEEK_API_KEY 或 DASHSCOPE_API_KEY。"
        />
      )}
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}

      <Card title="模型注册表">
        <Table
          rowKey="name"
          size="small"
          pagination={false}
          dataSource={models}
          columns={[
            { title: '模型', dataIndex: 'name' },
            { title: '供应商', dataIndex: 'provider' },
            { title: '优先级', dataIndex: 'priority', width: 80 },
            {
              title: '标签',
              dataIndex: 'tags',
              render: (tags: string[]) => tags.map((t) => <Tag key={t}>{t}</Tag>),
            },
            {
              title: '状态',
              dataIndex: 'available',
              width: 90,
              render: (v: boolean) => <Tag color={v ? 'green' : 'default'}>{v ? '可用' : '未配置密钥'}</Tag>,
            },
          ]}
        />
      </Card>

      <Card title="调用测试">
        <Space orientation="vertical" size={12} style={{ width: '100%' }}>
          <Space wrap>
            <span>任务</span>
            <Select value={task} onChange={setTask} style={{ width: 160 }} options={TASKS.map((t) => ({ value: t, label: t }))} />
            <span>指定模型</span>
            <Select
              allowClear
              placeholder="按任务自动路由"
              value={model}
              onChange={setModel}
              style={{ width: 200 }}
              options={models.map((m) => ({ value: m.name, label: m.name, disabled: !m.available }))}
            />
            <Button onClick={() => previewRoute()}>预览路由</Button>
          </Space>
          {chain && (
            <div>
              <Typography.Text type="secondary">降级链：</Typography.Text>
              {chain.length ? chain.map((m, i) => (
                <Tag key={m} color={i === 0 ? 'blue' : 'default'}>
                  {i + 1}. {m}
                </Tag>
              )) : <Typography.Text type="warning">无可用模型</Typography.Text>}
            </div>
          )}
          <Input.TextArea rows={3} value={prompt} onChange={(e) => setPrompt(e.target.value)} />
          <Button type="primary" loading={busy} disabled={!available.length} onClick={send}>
            发送
          </Button>
        </Space>
      </Card>

      {result && (
        <Card title="结果">
          <Space orientation="vertical" size={8} style={{ width: '100%' }}>
            <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{result.content}</Typography.Paragraph>
            <Descriptions
              size="small"
              column={4}
              items={[
                { key: 'm', label: '实际模型', children: result.model },
                { key: 'p', label: '供应商', children: result.provider },
                { key: 't', label: 'Token', children: `${result.prompt_tokens} + ${result.completion_tokens}` },
                { key: 'l', label: '耗时', children: `${result.latency_ms} ms` },
              ]}
            />
            {result.attempts.length > 0 && (
              <Alert
                type="warning"
                showIcon
                message="前面的模型调用失败，已降级"
                description={result.attempts.map((a) => `${a.model}: ${a.error} (${a.ms}ms)`).join('；')}
              />
            )}
          </Space>
        </Card>
      )}

      <Card title="最近调用">
        <Table
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={logs}
          columns={[
            { title: 'ID', dataIndex: 'id', width: 64 },
            { title: '任务', dataIndex: 'task' },
            { title: '模型', dataIndex: 'served_model', render: (v: string | null) => v ?? '—' },
            {
              title: '状态',
              dataIndex: 'status',
              render: (s: string) => <Tag color={s === 'success' ? 'green' : 'red'}>{s}</Tag>,
            },
            { title: 'Token', width: 100, render: (_: unknown, r: LLMLog) => `${r.prompt_tokens} + ${r.completion_tokens}` },
            { title: '耗时', dataIndex: 'latency_ms', width: 90, render: (v: number) => `${v} ms` },
            { title: '错误', dataIndex: 'error', ellipsis: true, render: (v: string | null) => v ?? '—' },
          ]}
        />
      </Card>
    </Space>
  )
}
