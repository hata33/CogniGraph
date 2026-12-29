import { Alert, Card, Col, Row, Space, Statistic, Steps, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'

import { api, errorText } from '../api/client'
import { useT } from '../i18n'
import { useAppStore } from '../stores/useAppStore'
import type { DocSummary } from '../types'

const PIPELINE_ZH = ['保存', '解析', '切分', '分类打标', '向量化（阶段 3）', '本体抽取（阶段 2）']
const PIPELINE_EN = ['Save', 'Parse', 'Chunk', 'Auto-tag', 'Embedding (phase 3)', 'Ontology extraction (phase 2)']

export default function Dashboard() {
  const { t, locale } = useT()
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
          {t('dashboard.tagline')}
        </Typography.Text>
      </div>

      {available === 0 && (
        <Alert
          type="info"
          showIcon
          message={t('dashboard.noKey')}
          description={t('dashboard.noKey.desc')}
        />
      )}
      {error && <Alert type="error" showIcon message={error} />}

      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title={t('dashboard.stat.docs')} value={docs?.length ?? '—'} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title={t('dashboard.stat.chunks')} value={docs ? chunks : '—'} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title={t('dashboard.models')} value={available} suffix={`/ ${models.length || '—'}`} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title={t('dashboard.stat.failed')} value={docs ? failed : '—'} valueStyle={{ color: failed ? '#cf1322' : undefined }} />
          </Card>
        </Col>
      </Row>

      <Card title={t('dashboard.pipeline')}>
        <Steps
          size="small"
          current={docs?.length ? 3 : 0}
          items={(locale === 'zh' ? PIPELINE_ZH : PIPELINE_EN).map((t) => ({ title: t }))}
        />
      </Card>

      <Card title={t('dashboard.modelRoute')}>
        {models.length === 0 && !error ? (
          <Typography.Text type="secondary">{t('common.loading')}</Typography.Text>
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
