/**
 * Ontology Studio（本体建模工作台）
 *
 * 本体 → 版本（draft 编辑 / published 只读 / 发布需过校验）→ 标签页：
 * 版本治理 / 概念（含属性）/ 关系 / 规则 / 能力 / 校验 / Diff / AI 抽取 / 实例 / 证据审核
 * 版本 Diff 回答"改了什么"；校验失败 422 的 issues 直接高亮。
 */

import { App as AntApp } from 'antd'
import {
  ApartmentOutlined,
  CheckOutlined,
  CheckCircleOutlined,
  CloseOutlined,
  DeleteOutlined,
  DiffOutlined,
  PlusOutlined,
  ReloadOutlined,
  SafetyCertificateOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Tree,
  Typography,
  theme,
} from 'antd'
import { useCallback, useEffect, useState } from 'react'

import { api, ontologyApi, errorText } from '../api/client'
import { useT } from '../i18n'
import PageHeader from '../components/PageHeader'
import { EntityTag } from '../components/EntityTag'
import type {
  ConceptDetail,
  CapabilityDetail,
  EvidenceInfo,
  OntologyInfo,
  OntologyVersion,
  RelationDetail,
  ValidationIssue,
  VersionDetail,
  InstanceDetail,
} from '../types'

export default function OntologyStudio() {
  const { t } = useT()
  const { token } = theme.useToken()
  const [error, setError] = useState<string | null>(null)
  const [issues, setIssues] = useState<ValidationIssue[] | null>(null)
  const [ontologies, setOntologies] = useState<OntologyInfo[]>([])
  const [ontId, setOntId] = useState<number | null>(null)
  const [versions, setVersions] = useState<OntologyVersion[]>([])
  const [versionId, setVersionId] = useState<number | null>(null)
  const [detail, setDetail] = useState<VersionDetail | null>(null)
  const [evidence, setEvidence] = useState<EvidenceInfo[]>([])
  const [busy, setBusy] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [form] = Form.useForm()
  const [conceptForm] = Form.useForm()
  const [relationForm] = Form.useForm()
  const [ruleForm] = Form.useForm()
  const [diff, setDiff] = useState<{ added: Record<string, string[]>; removed: Record<string, string[]> } | null>(null)
  const [extractReport, setExtractReport] = useState<import('../types').ExtractReport | null>(null)
  const [instances, setInstances] = useState<InstanceDetail[]>([])
  const [extractDocs, setExtractDocs] = useState<{ id: number; filename: string; title: string | null }[]>([])

  const wrap = useCallback(
    async (fn: () => Promise<void>) => {
      setBusy(true)
      setError(null)
      try {
        await fn()
      } catch (e) {
        setError(errorText(e))
      } finally {
        setBusy(false)
      }
    },
    [],
  )

  const loadOntologies = useCallback(async () => {
    const { ontologies: o } = await ontologyApi.ontologies()
    setOntologies(o)
    if (o.length && ontId == null) {
      setOntId(o[0].id)
    }
  }, [ontId])

  const loadVersions = useCallback(
    async (id: number) => {
      const { versions: v } = await ontologyApi.versions(id)
      setVersions(v)
      const draft = v.find((x) => x.status === 'draft') ?? v.find((x) => x.status === 'published') ?? v[0]
      if (draft) setVersionId(draft.id)
    },
    [],
  )

  const loadDetail = useCallback(async (vid: number) => {
    setDetail(await ontologyApi.version(vid))
    try {
      setInstances((await ontologyApi.instances(vid)).instances)
    } catch {
      setInstances([])
    }
  }, [])

  const loadEvidence = useCallback(async () => {
    setEvidence((await ontologyApi.evidence('pending')).evidence)
  }, [])

  useEffect(() => {
    wrap(async () => {
      await loadOntologies()
      await loadEvidence()
      try {
        setExtractDocs((await api.documents()).documents)
      } catch {
        setExtractDocs([])
      }
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (ontId != null) wrap(async () => loadVersions(ontId))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ontId])

  useEffect(() => {
    if (versionId != null) wrap(async () => loadDetail(versionId))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionId])

  const current = ontologies.find((o) => o.id === ontId)
  const currentVersion = versions.find((v) => v.id === versionId)
  const isDraft = currentVersion?.status === 'draft'
  const publishedVersions = versions.filter((v) => v.status !== 'draft')

  /** 校验 / Diff 结果的 token 语义标签 */
  const sevTag = (kind: 'ok' | 'error' | 'warn', text: string) => {
    const color =
      kind === 'ok' ? token.colorSuccess : kind === 'error' ? token.colorError : token.colorWarning
    const bg =
      kind === 'ok' ? token.colorSuccessBg : kind === 'error' ? token.colorErrorBg : token.colorWarningBg
    return (
      <Tag style={{ color, borderColor: color, background: bg }} icon={kind === 'ok' ? <CheckCircleOutlined /> : <WarningOutlined />}>
        {text}
      </Tag>
    )
  }

  const statusTag = (s: string) => {
    if (s === 'draft') return sevTag('warn', s)
    if (s === 'published') return sevTag('ok', s)
    return <Tag>{s}</Tag>
  }

  const createOntology = () =>
    wrap(async () => {
      const v = await form.validateFields()
      await ontologyApi.createOntology(v)
      setCreateOpen(false)
      form.resetFields()
      await loadOntologies()
    })

  const derive = () =>
    wrap(async () => {
      if (!ontId) return
      await ontologyApi.deriveVersion(ontId, '从 Debugger 派生')
      await loadVersions(ontId)
    })

  const validate = () =>
    wrap(async () => {
      if (!versionId) return
      const r = await ontologyApi.validate(versionId)
      setIssues(r.issues)
      if (r.ok) setError(null)
    })

  const publish = () =>
    wrap(async () => {
      if (!versionId) return
      await ontologyApi.publish(versionId, 'studio')
      setIssues([])
      if (ontId) await loadVersions(ontId)
      await loadDetail(versionId)
    })

  const addConcept = () =>
    wrap(async () => {
      if (!versionId) return
      const v = await conceptForm.validateFields()
      await ontologyApi.createConcept(versionId, v)
      conceptForm.resetFields()
      await loadDetail(versionId)
    })

  const deleteConcept = (id: number) =>
    wrap(async () => {
      if (!versionId) return
      await ontologyApi.deleteConcept(versionId, id)
      await loadDetail(versionId)
    })

  const addRelation = () =>
    wrap(async () => {
      if (!versionId) return
      const v = await relationForm.validateFields()
      await ontologyApi.createRelation(versionId, { ...v, confidence: v.kind === 'causal_hypothesis' ? 0.6 : null })
      relationForm.resetFields()
      await loadDetail(versionId)
    })

  const addRule = () =>
    wrap(async () => {
      if (!versionId) return
      const v = await ruleForm.validateFields()
      let when: Record<string, unknown>
      let then: Record<string, unknown>
      try {
        when = JSON.parse(v.when)
        then = JSON.parse(v.then)
      } catch {
        setError(t('ont.whenThenJsonError'))
        return
      }
      await ontologyApi.createRule(versionId, { slug: v.slug, code: v.code, name: v.name, when, then })
      ruleForm.resetFields()
      await loadDetail(versionId)
    })

  const reviewEvidence = (id: number, status: 'accepted' | 'rejected') =>
    wrap(async () => {
      await ontologyApi.reviewEvidence(id, status, 'studio')
      await loadEvidence()
    })

  const doExtract = (docId: number) =>
    wrap(async () => {
      const report = await ontologyApi.extractFromDoc({ document_id: docId, ontology_id: ontId ?? undefined })
      setExtractReport(report)
      if (ontId) await loadVersions(ontId)
      if (versionId) await loadDetail(versionId)
      await loadEvidence()
    })

  const addInstance = (v: { concept_id: number; name: string; attributes: Record<string, unknown> }) =>
    wrap(async () => {
      if (!versionId) return
      await ontologyApi.createInstance(versionId, v)
      await loadDetail(versionId)
    })

  const doDiff = () =>
    wrap(async () => {
      const nonDraft = publishedVersions[0]
      if (!versionId || !nonDraft || nonDraft.id === versionId) {
        setError(t('ont.needPublishedError'))
        return
      }
      const d = await ontologyApi.diff(nonDraft.id, versionId)
      setDiff({ added: d.added, removed: d.removed })
    })

  // 概念树：parent_id 分层
  const conceptTreeData = (() => {
    const concepts = detail?.concepts ?? []
    const roots = concepts.filter((c: ConceptDetail) => !c.parent_id)
    const build = (c: ConceptDetail): Record<string, unknown> => ({
      title: (
        <Space size={6}>
          <EntityTag type={c.kind} />
          <Typography.Text strong>{c.name}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{c.slug}</Typography.Text>
          {c.attributes.length > 0 && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{c.attributes.length} {t('ont.col.attributes')}</Typography.Text>}
          {isDraft && (
            <Popconfirm title={t('ont.deleteConceptConfirm')} onConfirm={() => deleteConcept(c.id)}>
              <Button size="small" type="link" danger icon={<DeleteOutlined />} />
            </Popconfirm>
          )}
        </Space>
      ),
      key: c.id,
      children: [
        ...concepts.filter((x: ConceptDetail) => x.parent_id === c.id).map(build),
        ...(c.attributes.length
          ? [
              {
                title: (
                  <span>
                    {c.attributes.map((a) => (
                      <Tag key={a.id} style={{ marginBottom: 4 }}>
                        {a.slug}
                        {a.required ? '*' : ''}:{a.datatype}
                        {a.unit ? `(${a.unit})` : ''}
                      </Tag>
                    ))}
                  </span>
                ),
                key: `${c.id}-attrs`,
                isLeaf: true,
              },
            ]
          : []),
      ],
    })
    return roots.map(build)
  })()

  const versionsTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Button icon={<PlusOutlined />} disabled={!isDraft || !current} onClick={derive}>
          {t('ont.derive')}
        </Button>
        <Button icon={<SafetyCertificateOutlined />} onClick={validate}>
          {t('ont.validate')}
        </Button>
        <Button type="primary" disabled={!isDraft} onClick={publish}>
          {t('ont.publish')}
        </Button>
        <Button icon={<DiffOutlined />} onClick={doDiff} disabled={publishedVersions.length === 0}>
          {t('ont.diff')}
        </Button>
        <Typography.Text type="secondary">
          {t('ont.current')}：{currentVersion ? `${currentVersion.version_label} (${currentVersion.status})` : '—'}
        </Typography.Text>
      </Space>
      <Descriptions
        size="small"
        column={3}
        items={[
          { key: 'p', label: t('ont.published'), children: current?.published_label ?? t('dbg.no') },
          { key: 'd', label: t('ont.draft'), children: current?.draft_label ?? t('dbg.no') },
          { key: 'dom', label: t('ont.domain'), children: current?.domain ?? '—' },
        ]}
      />
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={versions}
        onRow={(v) => ({ onClick: () => setVersionId(v.id), style: { cursor: 'pointer' } })}
        columns={[
          { title: t('ont.col.version'), dataIndex: 'version_label', width: 90 },
          {
            title: t('kh.col.status'),
            dataIndex: 'status',
            width: 110,
            render: (s: string) => statusTag(s),
          },
          {
            title: t('ont.col.elements'),
            render: (_: unknown, v: OntologyVersion) =>
              v.counts ? `${t('ont.tab.concepts')} ${v.counts.concepts} · ${t('ont.tab.relations')} ${v.counts.relations} · ${t('ont.tab.rules')} ${v.counts.rules} · ${t('ont.tab.capabilities')} ${v.counts.capabilities}` : '—',
          },
        ]}
      />
    </Space>
  )

  const conceptsTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      {isDraft ? (
        <Form form={conceptForm} layout="inline">
          <Form.Item name="slug" rules={[{ required: true, message: t('common.required') }]}>
            <Input placeholder={t('ont.slugPh')} style={{ width: 180 }} />
          </Form.Item>
          <Form.Item name="name" rules={[{ required: true, message: t('common.required') }]}>
            <Input placeholder={t('ont.namePh')} style={{ width: 160 }} />
          </Form.Item>
          <Form.Item name="kind" initialValue="entity">
            <Select style={{ width: 130 }} options={['entity', 'event', 'metric', 'document', 'role', 'rule_concept'].map((k) => ({ value: k, label: k }))} />
          </Form.Item>
          <Button type="primary" icon={<PlusOutlined />} loading={busy} onClick={addConcept}>
            {t('ont.addConcept')}
          </Button>
        </Form>
      ) : (
        <Alert type="info" showIcon message={t('ont.readonly')} />
      )}
      <Card size="small" styles={{ body: { padding: '8px 12px' } }}>
        {conceptTreeData.length ? (
          <Tree treeData={conceptTreeData} blockNode defaultExpandAll selectable={false} showLine />
        ) : (
          <Empty description={t('ont.noConcepts')} />
        )}
      </Card>
    </Space>
  )

  const relationsTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      {isDraft && (
        <Form form={relationForm} layout="inline">
          <Form.Item name="slug" rules={[{ required: true }]}>
            <Input placeholder="slug" style={{ width: 140 }} />
          </Form.Item>
          <Form.Item name="name" rules={[{ required: true }]}>
            <Input placeholder={t('eval.col.name')} style={{ width: 120 }} />
          </Form.Item>
          <Form.Item name="kind" initialValue="generic">
            <Select style={{ width: 170 }} options={['generic', 'ownership', 'compositional', 'temporal', 'causal_hypothesis', 'dependency'].map((k) => ({ value: k, label: k }))} />
          </Form.Item>
          <Form.Item name="domain_id">
            <Select placeholder={t('ont.domainConcept')} style={{ width: 150 }} allowClear options={(detail?.concepts ?? []).map((c: ConceptDetail) => ({ value: c.id, label: c.name }))} />
          </Form.Item>
          <Form.Item name="range_id">
            <Select placeholder={t('ont.rangeConcept')} style={{ width: 150 }} allowClear options={(detail?.concepts ?? []).map((c: ConceptDetail) => ({ value: c.id, label: c.name }))} />
          </Form.Item>
          <Button type="primary" icon={<PlusOutlined />} loading={busy} onClick={addRelation}>
            {t('ont.addRelation')}
          </Button>
        </Form>
      )}
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={detail?.relations ?? []}
        columns={[
          { title: 'slug', dataIndex: 'slug', width: 140 },
          { title: t('eval.col.name'), dataIndex: 'name' },
          {
            title: t('kh.col.type'),
            dataIndex: 'kind',
            width: 150,
            render: (k: string) =>
              k === 'causal_hypothesis' ? sevTag('warn', k) : sevTag('ok', k),
          },
          {
            title: 'domain → range',
            render: (_: unknown, r: RelationDetail) => {
              const cs = detail?.concepts ?? []
              const d = cs.find((c: ConceptDetail) => c.id === r.domain_id)?.name ?? '—'
              const rg = cs.find((c: ConceptDetail) => c.id === r.range_id)?.name ?? '—'
              return `${d} → ${rg}`
            },
          },
          { title: t('ont.col.confidence'), dataIndex: 'confidence', width: 80, render: (v: number | null) => v?.toFixed(2) ?? '—' },
        ]}
        locale={{ emptyText: <Empty description={t('ont.noRelations')} /> }}
      />
    </Space>
  )

  const rulesTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      {isDraft && (
        <Form form={ruleForm} layout="inline">
          <Form.Item name="slug" rules={[{ required: true }]}>
            <Input placeholder="slug" style={{ width: 130 }} />
          </Form.Item>
          <Form.Item name="code" rules={[{ required: true }]}>
            <Input placeholder={t('ont.codePh')} style={{ width: 140 }} />
          </Form.Item>
          <Form.Item name="name" rules={[{ required: true }]}>
            <Input placeholder={t('ont.ruleNamePh')} style={{ width: 130 }} />
          </Form.Item>
          <Form.Item name="when" rules={[{ required: true, message: t('ont.jsonRequired') }]} initialValue={JSON.stringify({ attr: 'debt_ratio', op: '>', value: 0.75 })}>
            <Input placeholder='when JSON，如 {"attr":"debt_ratio","op":">","value":0.75}' style={{ width: 260 }} />
          </Form.Item>
          <Form.Item name="then" rules={[{ required: true }]} initialValue={JSON.stringify({ level: 'HIGH', action: 'CREATE_WARNING' })}>
            <Input placeholder='then JSON，如 {"level":"HIGH"}' style={{ width: 220 }} />
          </Form.Item>
          <Button type="primary" icon={<PlusOutlined />} loading={busy} onClick={addRule}>
            {t('ont.addRule')}
          </Button>
        </Form>
      )}
      <Table
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={detail?.rules ?? []}
        columns={[
          { title: 'code', dataIndex: 'code', width: 140, render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: t('eval.col.name'), dataIndex: 'name', width: 150 },
          {
            title: t('ont.col.when'),
            dataIndex: 'when',
            render: (w: Record<string, unknown>) => <Typography.Text style={{ fontSize: 12 }}>{JSON.stringify(w)}</Typography.Text>,
          },
          {
            title: t('ont.col.then'),
            dataIndex: 'then',
            width: 220,
            render: (th: Record<string, unknown>) =>
              Object.entries(th).map(([k, v]) =>
                k === 'level' ? sevTag('error', `${k}=${String(v)}`) : <Tag key={k}>{k}={String(v)}</Tag>,
              ),
          },
        ]}
        locale={{ emptyText: <Empty description={t('ont.noRules')} /> }}
      />
    </Space>
  )

  const capabilitiesTab = (
    <Table
      rowKey="id"
      size="small"
      pagination={false}
      dataSource={detail?.capabilities ?? []}
      columns={[
        { title: 'slug', dataIndex: 'slug', width: 160 },
        { title: t('eval.col.name'), dataIndex: 'name' },
        {
          title: t('ont.col.steps'),
          dataIndex: 'steps',
          render: (steps: CapabilityDetail['steps']) =>
            steps.map((s, i) => (
              <Tag key={`${s.id}${i}`} style={s.uses.startsWith('llm.') ? { color: token.colorWarning, borderColor: token.colorWarning, background: token.colorWarningBg } : undefined}>
                {s.id}→{s.uses}
              </Tag>
            )),
        },
      ]}
      locale={{ emptyText: <Empty description="No capabilities yet (reused by Agents in phase 4)" /> }}
    />
  )

  const validateTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Button icon={<SafetyCertificateOutlined />} type="primary" onClick={validate} loading={busy}>
          {t('ont.validate')}
        </Button>
        <Button type="primary" disabled={!isDraft} onClick={publish} loading={busy}>
          {t('ont.publish')}
        </Button>
        <Typography.Text type="secondary">{t('ont.validateDesc')}</Typography.Text>
      </Space>
      {issues && (
        <Card
          size="small"
          title={
            issues.length === 0 ? (
              <Space size={6}>{sevTag('ok', t('ont.validateOk'))}</Space>
            ) : (
              <Space size={6}>{sevTag('error', t('ont.validateFail', { n: issues.length }))}</Space>
            )
          }
          extra={
            <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => setIssues(null)} />
          }
        >
          {issues.length > 0 && (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {issues.slice(0, 10).map((i, idx) => (
                <li key={idx}>
                  <Typography.Text code>{i.path}</Typography.Text> {i.message}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </Space>
  )

  const diffTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Button icon={<DiffOutlined />} onClick={doDiff} disabled={publishedVersions.length === 0} loading={busy}>
          {t('ont.diff')}
        </Button>
        <Typography.Text type="secondary">{t('ont.diffDesc')}</Typography.Text>
      </Space>
      <Card size="small" title={t('ont.diffTitle')}>
        {diff ? (
          <Space orientation="vertical" size={4} style={{ width: '100%' }}>
            {Object.entries(diff.added).map(([k, v]) =>
              v.length ? (
                <div key={`a${k}`}>
                  {sevTag('ok', `${t('ont.added')} ${k}`)} {v.join(', ')}
                </div>
              ) : null,
            )}
            {Object.entries(diff.removed).map(([k, v]) =>
              v.length ? (
                <div key={`r${k}`}>
                  {sevTag('error', `${t('ont.removed')} ${k}`)} {v.join(', ')}
                </div>
              ) : null,
            )}
          </Space>
        ) : (
          <Typography.Text type="secondary">{t('ont.diffEmpty')}</Typography.Text>
        )}
      </Card>
    </Space>
  )

  const evidenceTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space>
        <Button icon={<ReloadOutlined />} onClick={() => wrap(loadEvidence)}>
          {t('ont.refreshPending')}
        </Button>
        <Typography.Text type="secondary">
          AI 抽取的候选都挂证据；{t('ont.accept')}后证据与候选对象关联，{t('ont.reject')}则标记——这是「AI 产候选、人审核」的入口。
        </Typography.Text>
      </Space>
      <Table
        rowKey="id"
        size="small"
        pagination={{ pageSize: 8 }}
        dataSource={evidence}
        columns={[
          { title: 'ID', dataIndex: 'id', width: 60 },
          { title: t('ont.col.sourceText'), dataIndex: 'source_text', ellipsis: true },
          { title: t('rag.col.source'), dataIndex: 'extraction_method', width: 100, render: (m: string) => <Tag>{m}</Tag> },
          { title: t('ont.col.page'), dataIndex: 'page_number', width: 70, render: (v: number | null) => v ?? '—' },
          { title: t('ont.col.confidence'), dataIndex: 'confidence', width: 80, render: (v: number | null) => v?.toFixed(2) ?? '—' },
          {
            title: t('ont.col.review'),
            width: 140,
            render: (_: unknown, r: EvidenceInfo) => (
              <Space size={4}>
                <Button size="small" type="primary" icon={<CheckOutlined />} loading={busy} onClick={() => reviewEvidence(r.id, 'accepted')}>
                  {t('ont.accept')}
                </Button>
                <Button size="small" danger icon={<CloseOutlined />} loading={busy} onClick={() => reviewEvidence(r.id, 'rejected')}>
                  {t('ont.reject')}
                </Button>
              </Space>
            ),
          },
        ]}
        locale={{ emptyText: <Empty description="No pending evidence (produced by AI extraction since W4)" /> }}
      />
    </Space>
  )

  const extractTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      <Space wrap>
        <Select
          placeholder={t('ont.pickDoc')}
          style={{ width: 260 }}
          onChange={(v: number) => doExtract(v)}
          loading={busy}
          options={(extractDocs ?? []).map((d) => ({ value: d.id, label: d.title || d.filename }))}
        />
        <Typography.Text type="secondary">
          {t('ont.llmCandidateNote')}
        </Typography.Text>
      </Space>
      {extractReport && (
        <Card size="small" title={t('ont.extractReport', { model: extractReport.model })}>
          <Descriptions
            size="small"
            column={2}
            items={[
              { key: 'c', label: t('common.create'), children: Object.entries(extractReport.created).map(([k, v]) => `${k}×${v.length}`).join('  ') || '—' },
              { key: 'e', label: t('ont.tab.evidence'), children: `${extractReport.evidence_count}` },
            ]}
          />
          {extractReport.skipped.length > 0 && (
            <Alert
              type="warning"
              showIcon
              message={t('ont.skippedCandidates', { n: extractReport.skipped.length })}
              description={extractReport.skipped.map((s2) => `${s2.kind}: ${s2.name} — ${s2.reason}`).join('；')}
            />
          )}
        </Card>
      )}
    </Space>
  )

  const instancesTab = (
    <Space orientation="vertical" size={12} style={{ width: '100%' }}>
      {isDraft && <InstanceCreateForm concepts={detail?.concepts ?? []} onCreate={addInstance} busy={busy} />}
      <Table
        rowKey="id"
        size="small"
        pagination={{ pageSize: 8 }}
        dataSource={instances}
        columns={[
          { title: t('eval.col.name'), dataIndex: 'name' },
          { title: t('ont.tab.concepts'), dataIndex: 'concept_id', render: (cid: number) => detail?.concepts.find((c) => c.id === cid)?.name ?? cid },
          { title: t('ont.col.externalId'), dataIndex: 'external_id', render: (v: string | null) => v ?? '—' },
          {
            title: t('ont.col.attributes'),
            dataIndex: 'attributes',
            ellipsis: true,
            render: (a: Record<string, unknown>) => <Typography.Text style={{ fontSize: 12 }}>{JSON.stringify(a)?.slice(0, 60)}</Typography.Text>,
          },
        ]}
        locale={{ emptyText: <Empty description={t('ont.noInstances')} /> }}
      />
    </Space>
  )

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <PageHeader
        title="Ontology Studio"
        description={t('ont.desc')}
        extra={
          ontologies.length > 0 && (
            <>
              <Select
                style={{ width: 180 }}
                size="small"
                value={ontId}
                onChange={setOntId}
                options={ontologies.map((o) => ({ value: o.id, label: o.name }))}
              />
              <Select
                style={{ width: 150 }}
                size="small"
                value={versionId}
                onChange={setVersionId}
                placeholder={t('ont.col.version')}
                options={versions.map((v) => ({ value: v.id, label: `${v.version_label} (${v.status})` }))}
              />
              <Button size="small" icon={<ApartmentOutlined />} onClick={() => setCreateOpen(true)}>
                {t('ont.newOntology')}
              </Button>
            </>
          )
        }
      />
      {error && <Alert type="error" showIcon message={error} closable onClose={() => setError(null)} />}
      {ontologies.length === 0 ? (
        <Card>
          <Empty description="No ontology yet">
            <Button type="primary" onClick={() => setCreateOpen(true)}>
              Create the first ontology
            </Button>
          </Empty>
        </Card>
      ) : (
        <Tabs
          items={[
            { key: 'versions', label: t('ont.tab.versions'), children: versionsTab },
            { key: 'concepts', label: t('ont.tab.concepts'), children: conceptsTab },
            { key: 'relations', label: t('ont.tab.relations'), children: relationsTab },
            { key: 'rules', label: t('ont.tab.rules'), children: rulesTab },
            { key: 'capabilities', label: t('ont.tab.capabilities'), children: capabilitiesTab },
            { key: 'validate', label: t('ont.tab.validate'), children: validateTab },
            { key: 'diff', label: t('ont.tab.diff'), children: diffTab },
            { key: 'extract', label: t('ont.tab.extract'), children: extractTab },
            { key: 'instances', label: t('ont.tab.instances'), children: instancesTab },
            { key: 'evidence', label: t('ont.tab.evidence'), children: evidenceTab },
          ]}
        />
      )}

      <Modal title={t('ont.createOntology')} open={createOpen} onCancel={() => setCreateOpen(false)} onOk={createOntology} confirmLoading={busy}>
        <Form form={form} layout="vertical">
          <Form.Item name="name" label={t('eval.col.name')} rules={[{ required: true }]}>
            <Input placeholder={t('ont.nameExamplePh')} />
          </Form.Item>
          <Form.Item name="slug" label="slug" rules={[{ required: true }]}>
            <Input placeholder="investment" />
          </Form.Item>
          <Form.Item name="domain" label={t('ont.domainPlugin')}>
            <Input placeholder="investment" />
          </Form.Item>
          <Form.Item name="description" label={t('ont.description')}>
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  )
}


function InstanceCreateForm({
  concepts,
  onCreate,
  busy,
}: {
  concepts: ConceptDetail[]
  onCreate: (v: { concept_id: number; name: string; attributes: Record<string, unknown> }) => void
  busy: boolean
}) {
  const { message } = AntApp.useApp()
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const [form] = Form.useForm()
  const concept = concepts.find((c) => c.id === form.getFieldValue('concept_id'))
  return (
    <Space wrap>
      <Button icon={<PlusOutlined />} onClick={() => setOpen(true)}>
        {t('ont.addInstance')}
      </Button>
      <Modal
        title={t('ont.addInstance')}
        open={open}
        onCancel={() => setOpen(false)}
        onOk={async () => {
          const v = await form.validateFields()
          let attrs: Record<string, unknown> = {}
          try {
            attrs = v.attributes ? JSON.parse(v.attributes) : {}
          } catch {
            message.error(t('ont.attrJsonError'))
            return
          }
          onCreate({ concept_id: v.concept_id, name: v.name, attributes: attrs })
          setOpen(false)
          form.resetFields()
        }}
        confirmLoading={busy}
      >
        <Form form={form} layout="vertical">
          <Form.Item name="concept_id" label={t('ont.tab.concepts')} rules={[{ required: true }]}>
            <Select options={concepts.map((c) => ({ value: c.id, label: c.name }))} onChange={() => form.setFieldsValue({})} />
          </Form.Item>
          <Form.Item name="name" label={t('eval.col.name')} rules={[{ required: true }]}>
            <Input placeholder={t("ont.nameExamplePh")} />
          </Form.Item>
          <Form.Item name="attributes" label={t('ont.attrJson')}>
            <Input.TextArea rows={3} placeholder={concept ? `如 {${concept.attributes.map((a) => `"${a.slug}": ...`).join(', ')}}` : '{}'} />
          </Form.Item>
        </Form>
      </Modal>
    </Space>
  )
}
