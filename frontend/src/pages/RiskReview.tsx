/**
 * 风险评审工作台（PRD 首期业务场景：企业投后风险管理）
 *
 * 季度风险清单（BR-02 分级+依据）→ 担保传导说明（BR-03 直接/间接）→ 规则执行审计（BR-06 跨季度地基）
 * 免责声明：系统建议清单，风险认定与处置须经季度评审人工确认。
 */

import { AuditOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Empty, Input, Select, Space, Table, Tag, Typography, theme } from 'antd'
import { App as AntApp } from 'antd'
import { useCallback, useEffect, useState } from 'react'

import { errorText, ontologyApi, riskApi } from '../api/client'
import PageHeader from '../components/PageHeader'
import StatTile from '../components/StatTile'
import { useT } from '../i18n'
import type { RiskReviewRow, AuditEvaluation } from '../api/client'
import type { OntologyInfo, OntologyVersion } from '../types'

/** 语义色调（token 取色，不硬编码 hex） */
type Tone = 'error' | 'warning' | 'success' | 'primary' | 'neutral'

export default function RiskReview() {
  const { message } = AntApp.useApp()
  const { t } = useT()
  const { token } = theme.useToken()
  const [ontologies, setOntologies] = useState<OntologyInfo[]>([])
  const [versions, setVersions] = useState<OntologyVersion[]>([])
  const [versionId, setVersionId] = useState<number | null>(null)
  const [review, setReview] = useState<{
    level_counts: Record<string, number>
    enterprises: RiskReviewRow[]
    disclaimer: string
    version_label: string
  } | null>(null)
  const [auditLabel, setAuditLabel] = useState('')
  const [audit, setAudit] = useState<AuditEvaluation[]>([])
  const [batchId, setBatchId] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [exposure, setExposure] = useState<{
    root: string | null
    summary: string
    statements: { impact: string; text: string; counterparty: string; chain: string }[]
  } | null>(null)

  const TONE_STYLE: Record<Tone, { color: string; background: string; borderColor: string }> = {
    error: { color: token.colorError, background: token.colorErrorBg, borderColor: token.colorError },
    warning: { color: token.colorWarning, background: token.colorWarningBg, borderColor: token.colorWarning },
    success: { color: token.colorSuccess, background: token.colorSuccessBg, borderColor: token.colorSuccess },
    primary: { color: token.colorPrimary, background: token.colorPrimaryBg, borderColor: token.colorPrimary },
    neutral: { color: token.colorTextSecondary, background: token.colorFillQuaternary, borderColor: token.colorBorder },
  }

  const LEVEL_TONE: Record<string, Tone> = {
    HIGH: 'error', MEDIUM: 'warning', INFO: 'success', REVIEW_REQUIRED: 'primary',
  }
  const AUDIT_TONE: Record<string, Tone> = {
    hit: 'error', not_hit: 'neutral', missing_data: 'warning', error: 'error',
  }
  const IMPACT_TONE: Record<string, Tone> = { direct: 'error', indirect: 'warning' }

  const toneTag = (tone: Tone, text: string) => <Tag style={TONE_STYLE[tone]}>{text}</Tag>

  const loadOntologies = useCallback(async () => {
    try {
      const { ontologies: list } = await ontologyApi.ontologies()
      setOntologies(list)
    } catch (e) {
      message.error(errorText(e))
    }
  }, [message])

  const loadVersions = useCallback(
    async (ontologyId: number) => {
      try {
        const { versions: list } = await ontologyApi.versions(ontologyId)
        setVersions(list)
        const published = list.find(v => v.status === 'published')
        if (published) {
          setVersionId(published.id)
        }
      } catch (e) {
        message.error(errorText(e))
      }
    },
    [message],
  )

  const loadReview = useCallback(
    async (vid: number) => {
      setLoading(true)
      try {
        const r = await riskApi.review(vid)
        setReview(r)
      } catch (e) {
        message.error(errorText(e))
        setReview(null)
      } finally {
        setLoading(false)
      }
    },
    [message],
  )

  useEffect(() => {
    void loadOntologies()
  }, [loadOntologies])

  useEffect(() => {
    if (versionId != null) {
      void loadReview(versionId)
      setExposure(null)
      setAudit([])
      setBatchId(null)
    }
  }, [versionId, loadReview])

  const runAudit = async () => {
    if (versionId == null) return
    try {
      const batch = await riskApi.runAudit(versionId, auditLabel || undefined)
      setBatchId(batch.batch_id)
      message.success(t('risk.audit.doneMsg', { n: batch.n_evaluations }))
      const { evaluations } = await riskApi.queryAudit({ batch_id: batch.batch_id })
      setAudit(evaluations)
    } catch (e) {
      message.error(errorText(e))
    }
  }

  const showExposure = async (instanceName: string) => {
    const row = review?.enterprises.find(e => e.name === instanceName)
    if (!row || versionId == null) return
    // 实例 id 不在清单行里——用审计 API 的 instance 数据不可靠；从 review 行走
    // exposure 需要的是 instance_id；清单页先展示说明文本（summary 在 404/缺 id 时如实提示）
    try {
      // 通过 ontology 版本详情拿实例 id（列表页轻量：用 audit 行兜底）
      const detail = await ontologyApi.version(versionId)
      const inst = (detail as { instances?: { id: number; name: string }[] }).instances?.find(
        i => i.name === instanceName,
      )
      if (!inst) {
        message.warning(t('risk.exposure.needInstance'))
        return
      }
      const d = await riskApi.exposureExplain(versionId, inst.id)
      setExposure(d)
    } catch (e) {
      message.error(errorText(e))
    }
  }

  const reviewColumns = [
    {
      title: t('risk.col.enterprise'),
      dataIndex: 'name',
      width: 200,
      render: (name: string) => (
        <Button type="link" size="small" onClick={() => void showExposure(name)}>
          {name}
        </Button>
      ),
    },
    {
      title: t('risk.col.level'),
      dataIndex: 'level',
      width: 200,
      render: (level: string) => toneTag(LEVEL_TONE[level] ?? 'neutral', t('risk.level.' + level)),
    },
    {
      title: t('risk.col.period'),
      dataIndex: 'period',
      width: 90,
    },
    {
      title: t('risk.col.ruleHits'),
      dataIndex: 'rule_hits',
      render: (hits: RiskReviewRow['rule_hits']) =>
        hits.length ? (
          <Space direction="vertical" size={2}>
            {hits.map((h, i) => (
              <Typography.Text key={i} style={{ fontSize: 12 }}>
                <Tag style={TONE_STYLE[h.level === 'HIGH' ? 'error' : 'warning']}>{h.code}</Tag>
                {h.matched.join('；')}
                {h.then.basis ? (
                  <Typography.Text type="secondary">（{h.then.basis}）</Typography.Text>
                ) : null}
              </Typography.Text>
            ))}
          </Space>
        ) : (
          <Typography.Text type="secondary">—</Typography.Text>
        ),
    },
    {
      title: t('risk.col.keyFacts'),
      dataIndex: 'rule_hits',
      width: 130,
      render: (hits: RiskReviewRow['rule_hits']) => {
        const facts = Object.entries(hits[0]?.facts_used ?? {})
        return facts.length ? (
          <Typography.Text style={{ fontSize: 12 }}>
            {facts.map(([k, v]) => `${k}=${String(v)}`).join('；')}
          </Typography.Text>
        ) : (
          <Typography.Text type="secondary">{t('risk.col.missing')}：{hits.length ? '—' : t('risk.dataPending')}</Typography.Text>
        )
      },
    },
    {
      title: t('risk.col.missing'),
      dataIndex: 'missing_attrs',
      width: 130,
      render: (attrs: string[]) =>
        attrs.length ? toneTag('primary', attrs.join('、')) : <Typography.Text type="secondary">—</Typography.Text>,
    },
  ]

  const auditColumns = [
    { title: t('risk.col.enterprise'), dataIndex: 'instance_name', width: 200 },
    { title: t('risk.audit.col.rule'), dataIndex: 'rule_code', width: 220 },
    {
      title: t('risk.audit.col.status'),
      dataIndex: 'status',
      width: 110,
      render: (s: string) => toneTag(AUDIT_TONE[s] ?? 'neutral', t('risk.audit.status.' + s)),
    },
    {
      title: t('risk.col.keyFacts'),
      dataIndex: 'facts_used',
      render: (f: Record<string, unknown>) =>
        Object.keys(f).length ? (
          <Typography.Text style={{ fontSize: 12 }}>
            {Object.entries(f).map(([k, v]) => `${k}=${String(v)}`).join('；')}
          </Typography.Text>
        ) : (
          <Typography.Text type="secondary">—</Typography.Text>
        ),
    },
    {
      title: t('risk.audit.col.missing'),
      dataIndex: 'missing_attrs',
      width: 120,
      render: (m: string[]) => (m.length ? toneTag('primary', m.join('、')) : null),
    },
    { title: t('risk.audit.col.batch'), dataIndex: 'label', width: 100, render: (l: string | null) => l ?? batchId?.slice(0, 8) },
  ]

  return (
    <div>
      <PageHeader
        title={t('risk.title')}
        description={review?.disclaimer}
        extra={
          <Space wrap>
            <Select
              placeholder={t('risk.selectOntology')}
              style={{ width: 220 }}
              onChange={id => void loadVersions(Number(id))}
              options={ontologies.map(o => ({ value: o.id, label: o.name }))}
            />
            <Select
              placeholder={t('risk.selectVersion')}
              style={{ width: 200 }}
              value={versionId}
              onChange={setVersionId}
              options={versions
                .filter(v => v.status === 'published')
                .map(v => ({ value: v.id, label: `${v.version_label}（published）` }))}
            />
            <Button
              icon={<ReloadOutlined />}
              onClick={() => versionId != null && void loadReview(versionId)}
            >
              {t('risk.reviewList')}
            </Button>
          </Space>
        }
      />

      {review && (
        <Space direction="vertical" style={{ width: '100%' }} size={16}>
          {/* 分级统计：只展示 API 返回的 level_counts */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))', gap: 12 }}>
            {Object.entries(review.level_counts).map(([level, n]) => (
              <StatTile
                key={level}
                label={t('risk.level.' + level)}
                value={n}
                tone={LEVEL_TONE[level] === 'error' ? 'error' : LEVEL_TONE[level] === 'warning' ? 'warning' : LEVEL_TONE[level] === 'success' ? 'success' : 'default'}
              />
            ))}
          </div>

          <Table
            rowKey="name"
            size="small"
            loading={loading}
            columns={reviewColumns}
            dataSource={review.enterprises}
            pagination={false}
            expandable={{
              expandedRowRender: (row: RiskReviewRow) => (
                <Space direction="vertical" size={8} style={{ width: '100%' }}>
                  {row.evidence.length > 0 && (
                    <Card size="small" title={<span style={{ fontSize: 13 }}>{t('risk.evidence')}</span>}>
                      <Space direction="vertical" size={4} style={{ width: '100%' }}>
                        {row.evidence.map((ev, i) => (
                          <Typography.Text key={i} type="secondary" style={{ fontSize: 12 }}>
                            {ev.source_text}
                          </Typography.Text>
                        ))}
                      </Space>
                    </Card>
                  )}
                  {row.suggested_actions.length > 0 && (
                    <Card size="small" title={<span style={{ fontSize: 13 }}>{t('risk.suggestion')}</span>}>
                      <Space direction="vertical" size={4} style={{ width: '100%' }}>
                        {row.suggested_actions.map((a, i) => (
                          <Typography.Text key={i} style={{ fontSize: 12 }}>
                            {a.action}
                            {a.deadline_workdays ? `（${t('risk.suggestion.deadline', { n: a.deadline_workdays })}）` : ''} —— {a.basis} · {a.note}
                          </Typography.Text>
                        ))}
                      </Space>
                    </Card>
                  )}
                  {row.guarantee_exposure.length > 0 && (
                    <Space direction="vertical" size={2}>
                      {row.guarantee_exposure.map((g, i) => (
                        <Typography.Text key={i} style={{ fontSize: 12 }}>
                          {g.direction === 'provides'
                            ? t('risk.guarantee.provides', { party: g.counterparty, relation: g.relation })
                            : t('risk.guarantee.receives', { party: g.counterparty, relation: g.relation })}
                        </Typography.Text>
                      ))}
                    </Space>
                  )}
                </Space>
              ),
            }}
          />

          {exposure && (
            <Card title={t('risk.exposure.title', { root: exposure.root ?? '' })} size="small">
              <Typography.Paragraph type="secondary">{exposure.summary}</Typography.Paragraph>
              {exposure.statements.length ? (
                exposure.statements.map((s, i) => (
                  <Typography.Paragraph key={i}>
                    {toneTag(IMPACT_TONE[s.impact] ?? 'warning', s.impact === 'direct' ? t('risk.exposure.direct') : t('risk.exposure.indirect'))}
                    {s.text}
                  </Typography.Paragraph>
                ))
              ) : (
                <Empty description={t('risk.exposure.empty')} />
              )}
            </Card>
          )}
        </Space>
      )}

      <Card
        title={t('risk.audit.title')}
        size="small"
        style={{ marginTop: 16 }}
      >
        <Space wrap style={{ marginBottom: 12 }}>
          <Input
            placeholder={t('risk.audit.batchLabel')}
            style={{ width: 180 }}
            value={auditLabel}
            onChange={e => setAuditLabel(e.target.value)}
          />
          <Button type="primary" icon={<ThunderboltOutlined />} onClick={() => void runAudit()} disabled={versionId == null}>
            {t('risk.audit.run')}
          </Button>
          <Button icon={<AuditOutlined />} onClick={() => void loadOntologies()}>
            {t('risk.audit.pickOntology')}
          </Button>
          {batchId && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {t('risk.audit.col.batch')}：{batchId.slice(0, 8)}
            </Typography.Text>
          )}
        </Space>
        {audit.length ? (
          <Table rowKey={r => `${r.instance_name}-${r.rule_code}-${r.batch_id}`} size="small" columns={auditColumns} dataSource={audit} pagination={{ pageSize: 10 }} />
        ) : (
          <Alert type="info" showIcon message={t('risk.audit.empty')} />
        )}
      </Card>
    </div>
  )
}
