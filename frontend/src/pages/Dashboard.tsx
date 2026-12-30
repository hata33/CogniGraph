import { Alert, Card, Col, Row, Space, Steps } from 'antd'
import { useEffect, useState } from 'react'

import { api, errorText } from '../api/client'
import PageHeader from '../components/PageHeader'
import StatTile from '../components/StatTile'
import StatusBadge from '../components/StatusBadge'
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
      <PageHeader title={t('menu.overview')} description={t('dashboard.tagline')} />

      {available === 0 && (
        <Alert
          type="info"
          showIcon
          message={t('dashboard.noKey')}
          description={t('dashboard.noKey.desc')}
        />
      )}
      {error && <Alert type="error" showIcon message={error} />}

      <Row gutter={[12, 12]}>
        <Col xs={12} md={6}>
          <StatTile label={t('dashboard.stat.docs')} value={docs?.length ?? '—'} />
        </Col>
        <Col xs={12} md={6}>
          <StatTile label={t('dashboard.stat.chunks')} value={docs ? chunks : '—'} />
        </Col>
        <Col xs={12} md={6}>
          <StatTile label={t('dashboard.models')} value={available} suffix={`/ ${models.length || '—'}`} />
        </Col>
        <Col xs={12} md={6}>
          <StatTile label={t('dashboard.stat.failed')} value={docs ? failed : '—'} tone={failed ? 'error' : 'default'} />
        </Col>
      </Row>

      <Card size="small" title={t('dashboard.pipeline')}>
        <Steps
          size="small"
          current={docs?.length ? 3 : 0}
          items={(locale === 'zh' ? PIPELINE_ZH : PIPELINE_EN).map((label) => ({ title: label }))}
        />
      </Card>

      <Card size="small" title={t('dashboard.modelRoute')}>
        {models.length === 0 && !error ? (
          <Alert type="info" showIcon message={t('common.loading')} />
        ) : (
          <Space wrap size={16}>
            {models.map((m) => (
              <StatusBadge
                key={m.name}
                status={m.available ? 'available' : 'noKey'}
                text={`${m.name} · ${m.provider}`}
              />
            ))}
          </Space>
        )}
      </Card>
    </Space>
  )
}
