/**
 * 风险评审工作台（PRD 首期业务场景：企业投后风险管理）
 *
 * 季度风险清单（BR-02 分级+依据）→ 担保传导说明（BR-03 直接/间接）→ 规则执行审计（BR-06 跨季度地基）
 * 免责声明：系统建议清单，风险认定与处置须经季度评审人工确认。
 */

import { AuditOutlined, ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Descriptions, Empty, Input, Select, Space, Table, Tag, Typography } from 'antd'
import { App as AntApp } from 'antd'
import { useCallback, useEffect, useState } from 'react'

import { errorText, ontologyApi, riskApi } from '../api/client'
import type { RiskReviewRow, AuditEvaluation } from '../api/client'
import type { OntologyInfo, OntologyVersion } from '../types'

const levelMeta: Record<string, { color: string; label: string }> = {
  HIGH: { color: 'red', label: '高风险（立即处理）' },
  MEDIUM: { color: 'orange', label: '关注（持续观察）' },
  INFO: { color: 'green', label: '正常' },
  REVIEW_REQUIRED: { color: 'purple', label: '待补件（缺数据不判安全）' },
}

const auditStatusMeta: Record<string, { color: string; label: string }> = {
  hit: { color: 'red', label: '命中' },
  not_hit: { color: 'default', label: '未命中' },
  missing_data: { color: 'purple', label: '缺数据' },
  error: { color: 'volcano', label: '评估异常' },
}

export default function RiskReview() {
  const { message } = AntApp.useApp()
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
      message.success(`审计批次已生成：${batch.n_evaluations} 条判定记录`)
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
        message.warning('未找到该企业实例，请先生成审计批次获取实例数据')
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
      title: '企业',
      dataIndex: 'name',
      width: 200,
      render: (name: string) => (
        <Button type="link" size="small" onClick={() => void showExposure(name)}>
          {name}
        </Button>
      ),
    },
    {
      title: '等级',
      dataIndex: 'level',
      width: 160,
      render: (level: string) => <Tag color={levelMeta[level]?.color}>{levelMeta[level]?.label ?? level}</Tag>,
    },
    {
      title: '报告期',
      dataIndex: 'period',
      width: 90,
    },
    {
      title: '命中条款',
      dataIndex: 'rule_hits',
      render: (hits: RiskReviewRow['rule_hits']) =>
        hits.length ? (
          <Space direction="vertical" size={2}>
            {hits.map((h, i) => (
              <Typography.Text key={i} style={{ fontSize: 12 }}>
                <Tag color={h.level === 'HIGH' ? 'red' : 'orange'}>{h.code}</Tag>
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
      title: '关键数值',
      dataIndex: 'rule_hits',
      width: 130,
      render: (hits: RiskReviewRow['rule_hits']) => {
        const facts = Object.entries(hits[0]?.facts_used ?? {})
        return facts.length ? (
          <Typography.Text style={{ fontSize: 12 }}>
            {facts.map(([k, v]) => `${k}=${String(v)}`).join('；')}
          </Typography.Text>
        ) : (
          <Typography.Text type="secondary">缺：{hits.length ? '—' : '数据待补'}</Typography.Text>
        )
      },
    },
    {
      title: '待补件',
      dataIndex: 'missing_attrs',
      width: 130,
      render: (attrs: string[]) =>
        attrs.length ? <Tag color="purple">{attrs.join('、')}</Tag> : <Typography.Text type="secondary">—</Typography.Text>,
    },
  ]

  const auditColumns = [
    { title: '企业', dataIndex: 'instance_name', width: 200 },
    { title: '规则', dataIndex: 'rule_code', width: 220 },
    {
      title: '判定',
      dataIndex: 'status',
      width: 110,
      render: (s: string) => <Tag color={auditStatusMeta[s]?.color}>{auditStatusMeta[s]?.label ?? s}</Tag>,
    },
    {
      title: '关键数值',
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
      title: '缺失',
      dataIndex: 'missing_attrs',
      width: 120,
      render: (m: string[]) => (m.length ? <Tag color="purple">{m.join('、')}</Tag> : null),
    },
    { title: '批次', dataIndex: 'label', width: 100, render: (l: string | null) => l ?? batchId?.slice(0, 8) },
  ]

  return (
    <Space direction="vertical" style={{ width: '100%' }} size="large">
      <Card
        title="风险评审（PRD 首期：企业投后风险管理）"
        extra={
          <Space>
            <Button icon={<ReloadOutlined />} onClick={() => versionId != null && void loadReview(versionId)}>
              刷新清单
            </Button>
          </Space>
        }
      >
        <Space wrap style={{ marginBottom: 16 }}>
          <Select
            placeholder="选择本体"
            style={{ width: 240 }}
            onChange={id => void loadVersions(Number(id))}
            options={ontologies.map(o => ({ value: o.id, label: o.name }))}
          />
          <Select
            placeholder="选择已发布版本"
            style={{ width: 220 }}
            value={versionId}
            onChange={setVersionId}
            options={versions
              .filter(v => v.status === 'published')
              .map(v => ({ value: v.id, label: `${v.version_label}（published）` }))}
          />
        </Space>

        {review && (
          <>
            <Alert type="info" showIcon message={review.disclaimer} style={{ marginBottom: 12 }} />
            <Descriptions size="small" column={4} style={{ marginBottom: 12 }}>
              {Object.entries(review.level_counts).map(([level, n]) => (
                <Descriptions.Item key={level} label={levelMeta[level]?.label ?? level}>
                  <Typography.Text strong>{n}</Typography.Text>
                </Descriptions.Item>
              ))}
            </Descriptions>
            <Table
              rowKey="name"
              size="small"
              loading={loading}
              columns={reviewColumns}
              dataSource={review.enterprises}
              pagination={false}
              expandable={{
                expandedRowRender: (row: RiskReviewRow) => (
                  <Space direction="vertical" size={2} style={{ width: '100%' }}>
                    {row.evidence.map((ev, i) => (
                      <Typography.Text key={i} type="secondary" style={{ fontSize: 12 }}>
                        证据：{ev.source_text}
                      </Typography.Text>
                    ))}
                    {row.suggested_actions.map((a, i) => (
                      <Typography.Text key={i} style={{ fontSize: 12 }}>
                        建议：{a.action}
                        {a.deadline_workdays ? `（期限 ${a.deadline_workdays} 个工作日）` : ''} —— {a.basis} · {a.note}
                      </Typography.Text>
                    ))}
                    {row.guarantee_exposure.map((g, i) => (
                      <Typography.Text key={i} style={{ fontSize: 12 }}>
                        担保：{g.direction === 'provides' ? '为' : '受'} {g.counterparty} {g.relation}
                      </Typography.Text>
                    ))}
                  </Space>
                ),
              }}
            />
          </>
        )}
      </Card>

      {exposure && (
        <Card title={`担保传导说明：${exposure.root ?? ''}`} size="small">
          <Typography.Paragraph type="secondary">{exposure.summary}</Typography.Paragraph>
          {exposure.statements.length ? (
            exposure.statements.map((s, i) => (
              <Typography.Paragraph key={i}>
                <Tag color={s.impact === 'direct' ? 'red' : 'orange'}>
                  {s.impact === 'direct' ? '直接担保人' : '间接影响'}
                </Tag>
                {s.text}
              </Typography.Paragraph>
            ))
          ) : (
            <Empty description="未识别到传导路径" />
          )}
        </Card>
      )}

      <Card
        title="规则执行审计（跨季度判定记录）"
        size="small"
        extra={
          <Space>
            <Input
              placeholder="批次标签（如 2026Q3）"
              style={{ width: 160 }}
              value={auditLabel}
              onChange={e => setAuditLabel(e.target.value)}
            />
            <Button type="primary" icon={<ThunderboltOutlined />} onClick={() => void runAudit()} disabled={versionId == null}>
              生成审计批次
            </Button>
            <Button icon={<AuditOutlined />} onClick={() => void loadOntologies()}>
              重选本体
            </Button>
          </Space>
        }
      >
        {audit.length ? (
          <Table rowKey={r => `${r.instance_name}-${r.rule_code}-${r.batch_id}`} size="small" columns={auditColumns} dataSource={audit} pagination={{ pageSize: 10 }} />
        ) : (
          <Empty description="尚无审计记录——生成批次后可查看每家企业被每条规则的判定（含缺数据记录，不冒充安全）" />
        )}
      </Card>
    </Space>
  )
}
