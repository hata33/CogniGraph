import { Alert, Card, Col, Row, Space, Statistic, Steps, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'

import { api, errorText } from '../api/client'
import { useT } from '../i18n'
import { useAppStore } from '../stores/useAppStore'
import type { DocSummary } from '../types'

const PIPELINE = ['保存', '解析', '切分', '分类打标', '向量化（阶段 3）', '本体抽取（阶段 2）']

export default function Dashboard() {
  const { t } = useT()
  const models = useAppStore((s) => s.models)
  const [docs, setDocs] = useState<DocSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.documents().then(
      ({ documents }) => setDocs(documents),
      (e) => setError(errorText(e)),
    )
  }, [])

  const available = models.filter((m) => m.available).length
  const chunks = docs?.reduce((n, d) => n + d.chunk_count, 0) ?? 0
  const failed = docs?.filter((d) => d.status === 'failed').length ?? 0

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('menu.overview')}
        </Typography.Title>
        <Typography.Text type="secondary">
          让 AI 成为受企业知识、规则、数据和权限约束的可靠执行者
        </Typography.Text>
      </div>

      {available === 0 && (
        <Alert
          type="info"
          showIcon
          message="尚未配置模型密钥"
          description="文档可以解析和切分，但分类打标与模型调用不可用。请在 backend/.env 中设置 DEEPSEEK_API_KEY 和/或 DASHSCOPE_API_KEY。"
        />
      )}
      {error && <Alert type="error" showIcon message={error} />}

      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="文档" value={docs?.length ?? '—'} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="分块" value={docs ? chunks : '—'} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="可用模型" value={available} suffix={`/ ${models.length || '—'}`} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="解析失败" value={docs ? failed : '—'} valueStyle={{ color: failed ? '#cf1322' : undefined }} />
          </Card>
        </Col>
      </Row>

      <Card title="知识入库流水线">
        <Steps
          size="small"
          current={docs?.length ? 3 : 0}
          items={PIPELINE.map((t) => ({ title: t }))}
        />
      </Card>

      <Card title="模型路由">
        {models.length === 0 && !error ? (
          <Typography.Text type="secondary">加载中…</Typography.Text>
        ) : (
          <Space wrap>
            {models.map((m) => (
              <Tag key={m.name} color={m.available ? 'green' : 'default'}>
                {m.name} · {m.provider}
              </Tag>
            ))}
          </Space>
        )}
      </Card>
    </Space>
  )
}
