/** 后端 API 客户端。失败时抛出带状态码和后端 detail 的错误。 */

import type {
  AgentEvent,
  AgentRun,
  ChatMessage,
  ChatResult,
  CheckpointInfo,
  CompareResult,
  ConceptDetail,
  ContextSnapshot,
  DocDetail,
  DocSummary,
  EvalDataset,
  EvalExperimentDetail,
  EvalExperimentSummary,
  EvaluatorInfo,
  EvidenceInfo,
  GraphIndexInfo,
  LLMLog,
  ModelInfo,
  OntologyInfo,
  OntologyVersion,
  RelationDetail,
  RuleDetail,
  RunStateSnapshot,
  UnifiedCompareResult,
  UnifiedSearchResult,
  ValidationIssue,
  RagCompareResult,
  RagSearchResult,
  VersionDetail,
} from '../types'

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

const BASE = import.meta.env.VITE_API_BASE ?? ''

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = await res.json()
      if (body?.detail) detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch {
      // 非 JSON 响应，保留 statusText
    }
    throw new ApiError(res.status, detail)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
})

export const api = {
  health: () => request<{ status: string; app: string }>('/api/health'),

  // ---- LLM Gateway ----
  models: () => request<{ models: ModelInfo[] }>('/api/llm/models'),
  route: (task: string, model?: string) =>
    request<{ task: string; requested: string | null; chain: string[] }>(
      `/api/llm/route?task=${encodeURIComponent(task)}${model ? `&model=${encodeURIComponent(model)}` : ''}`,
    ),
  chat: (body: {
    messages: ChatMessage[]
    task?: string
    model?: string
    temperature?: number
    max_tokens?: number
    json_mode?: boolean
  }) => request<ChatResult>('/api/llm/chat', json(body)),
  logs: (limit = 50) => request<{ logs: LLMLog[] }>(`/api/llm/logs?limit=${limit}`),

  // ---- Knowledge Hub ----
  documents: (params?: { status?: string; category?: string }) => {
    const q = new URLSearchParams()
    if (params?.status) q.set('status', params.status)
    if (params?.category) q.set('category', params.category)
    const qs = q.toString()
    return request<{ documents: DocSummary[] }>(`/api/documents${qs ? `?${qs}` : ''}`)
  },
  document: (id: number) => request<DocDetail>(`/api/documents/${id}`),
  deleteDocument: (id: number) => request<void>(`/api/documents/${id}`, { method: 'DELETE' }),
  uploadText: (filename: string, content: string, chunkStrategy = 'window', indexMode = 'native', indexName = 'default') =>
    request<DocSummary>(
      '/api/documents/text',
      json({ filename, content, chunk_strategy: chunkStrategy, index_mode: indexMode, index_name: indexName }),
    ),
  uploadFile: async (file: File, indexMode = 'native', indexName = 'default') => {
    const form = new FormData()
    form.append('file', file)
    form.append('index_mode', indexMode)
    form.append('index_name', indexName)
    // 不能手动设 Content-Type，交给浏览器带 boundary
    return request<DocSummary>('/api/documents', { method: 'POST', body: form })
  },
}

// ---- Agent Runtime / Observability ----

export interface RunResultView {
  run_id: string
  status: string
  iteration: number
  final_content: string | null
  error: string | null
  usage: Record<string, number>
  pending_approval: { tool_call: { id: string; name: string; arguments: Record<string, unknown> } } | null
}

export const agentApi = {
  runs: (status?: string) =>
    request<{ runs: AgentRun[] }>(`/api/agent/runs${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  runTask: (body: { task: string; max_iterations?: number; token_budget?: number }) =>
    request<RunResultView>('/api/agent/run', json(body)),
  run: (runId: string) => request<AgentRun>(`/api/agent/runs/${runId}`),
  events: (runId: string) =>
    request<{ run_id: string; events: AgentEvent[] }>(`/api/agent/runs/${runId}/events`),
  checkpoints: (runId: string) =>
    request<{ checkpoints: CheckpointInfo[] }>(`/api/agent/runs/${runId}/checkpoints`),
  checkpoint: (runId: string, iteration: number) =>
    request<{ iteration: number; status: string; reason: string; state: RunStateSnapshot }>(
      `/api/agent/runs/${runId}/checkpoints/${iteration}`,
    ),
  context: (runId: string, iteration: number) =>
    request<{ run_id: string; iteration: number; context: ContextSnapshot }>(
      `/api/agent/runs/${runId}/context/${iteration}`,
    ),
  resume: (runId: string, approved: boolean, by?: string, note?: string) =>
    request<RunResultView>(`/api/agent/runs/${runId}/resume`, json({ approved, by, note })),
  tools: () => request<{ tools: { name: string; description: string; parameters: unknown }[] }>('/api/agent/tools'),
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}


// ---- Evaluation Lab ----

export const evalApi = {
  evaluators: () => request<{ evaluators: EvaluatorInfo[] }>('/api/eval/evaluators'),
  datasets: () => request<{ datasets: EvalDataset[] }>('/api/eval/datasets'),
  dataset: (id: string) => request<EvalDataset>(`/api/eval/datasets/${id}`),
  createDataset: (body: { name: string; kind: string; description?: string; cases: unknown[] }) =>
    request<EvalDataset>('/api/eval/datasets', json(body)),
  deleteDataset: (id: string) => request<void>(`/api/eval/datasets/${id}`, { method: 'DELETE' }),
  synthesize: (n: number) => request<EvalDataset>('/api/eval/datasets/synthesize', json({ name: `synthetic-${Date.now()}`, n })),
  runExperiment: (body: {
    dataset_id: string
    label: string
    target_type: string
    target_config: Record<string, unknown>
    evaluators: { type: string; params?: Record<string, unknown>; weight?: number }[]
    provider?: 'native' | 'deepeval'
  }) => request<{ experiment_id: string; summary: EvalExperimentDetail['result']; label: string }>('/api/eval/experiments/run', json(body)),
  experiments: (datasetId?: string) =>
    request<{ experiments: EvalExperimentSummary[] }>(
      `/api/eval/experiments${datasetId ? `?dataset_id=${encodeURIComponent(datasetId)}` : ''}`,
    ),
  experiment: (id: string) => request<EvalExperimentDetail>(`/api/eval/experiments/${id}`),
  compare: (experimentIds: string[], labels: string[]) =>
    request<CompareResult>('/api/eval/compare', json({ experiment_ids: experimentIds, labels })),
  humanReview: (experimentId: string, caseId: string, passed: boolean, by: string, note?: string) =>
    request<{ human_pass_rate: number | null }>(
      `/api/eval/experiments/${experimentId}/human-review`,
      json({ case_id: caseId, passed, by, note }),
    ),
}

// ---- Ontology Studio ----

export const ontologyApi = {
  ontologies: () => request<{ ontologies: OntologyInfo[] }>('/api/ontology/ontologies'),
  createOntology: (body: { name: string; slug: string; description?: string; domain?: string }) =>
    request<OntologyInfo>('/api/ontology/ontologies', json(body)),
  versions: (ontologyId: number) =>
    request<{ versions: OntologyVersion[] }>(`/api/ontology/ontologies/${ontologyId}/versions`),
  deriveVersion: (ontologyId: number, notes?: string) =>
    request<OntologyVersion>(`/api/ontology/ontologies/${ontologyId}/versions`, json({ notes })),
  version: (versionId: number) => request<VersionDetail>(`/api/ontology/versions/${versionId}?full=true`),
  publish: (versionId: number, by: string) =>
    request<Record<string, unknown>>(`/api/ontology/versions/${versionId}/publish`, json({ published_by: by })),
  validate: (versionId: number) =>
    request<{ ok: boolean; issues: ValidationIssue[] }>(`/api/ontology/versions/${versionId}/validate`),
  diff: (a: number, b: number) =>
    request<{ added: Record<string, string[]>; removed: Record<string, string[]>; changed: Record<string, unknown> }>(
      `/api/ontology/versions/${a}/diff/${b}`,
    ),
  createConcept: (versionId: number, body: { slug: string; name: string; kind?: string; description?: string }) =>
    request<ConceptDetail>(`/api/ontology/versions/${versionId}/concepts`, json(body)),
  deleteConcept: (versionId: number, conceptId: number) =>
    request<void>(`/api/ontology/versions/${versionId}/concepts/${conceptId}`, { method: 'DELETE' }),
  createRelation: (
    versionId: number,
    body: { slug: string; name: string; kind?: string; domain_id?: number | null; range_id?: number | null; confidence?: number | null },
  ) => request<RelationDetail>(`/api/ontology/versions/${versionId}/relations`, json(body)),
  createRule: (
    versionId: number,
    body: { slug: string; code: string; name: string; when: Record<string, unknown>; then: Record<string, unknown> },
  ) => request<RuleDetail>(`/api/ontology/versions/${versionId}/rules`, json(body)),
  evidence: (status?: string) =>
    request<{ evidence: EvidenceInfo[] }>(`/api/ontology/evidence${status ? `?status=${status}` : ''}`),
  extractFromDoc: (body: { document_id: number; ontology_id?: number; created_by?: string }) =>
    request<import('../types').ExtractReport>('/api/ontology/extract', json(body)),
  documents: () => request<{ documents: { id: number; filename: string; title: string | null }[] }>('/api/documents'),
  instances: (versionId: number) =>
    request<{ instances: import('../types').InstanceDetail[] }>(`/api/ontology/versions/${versionId}/instances`),
  createInstance: (
    versionId: number,
    body: { concept_id: number; name: string; external_id?: string; attributes: Record<string, unknown> },
  ) => request<import('../types').InstanceDetail>(`/api/ontology/versions/${versionId}/instances`, json(body)),
  deleteInstance: (versionId: number, id: number) =>
    request<void>(`/api/ontology/versions/${versionId}/instances/${id}`, { method: 'DELETE' }),
  reviewEvidence: (id: number, status: 'accepted' | 'rejected', by: string) =>
    request<EvidenceInfo>(`/api/ontology/evidence/${id}/review`, json({ status, reviewed_by: by })),
}


// ---- RAG Engine ----

export const ragApi = {
  build: (force: boolean) => request<{ name: string; embedder: string; chunks: number }>('/api/rag/index/build', json({ force })),
  indexes: () =>
    request<{ indexes: { name: string; embedder: string; chunk_count: number; built_at: string | null; build_ms: number }[] }>(
      '/api/rag/index',
    ),
  search: (body: { query: string; mode?: string; top_k?: number; rewrite?: boolean; rerank?: boolean | string }) =>
    request<RagSearchResult>('/api/rag/search', json(body)),
  compare: (body: { query: string; top_k?: number }) => request<RagCompareResult>('/api/rag/compare', json(body)),
  unifiedSearch: (body: {
    query: string
    provider: 'native' | 'lightrag'
    mode: string
    top_k?: number
    index_name?: string
    rerank?: boolean
    rewrite?: boolean
    only_context?: boolean
  }) => request<UnifiedSearchResult>('/api/rag/unified/search', json(body)),
  unifiedCompare: (body: { query: string; top_k?: number; index_name?: string; plans?: Record<string, string>[] }) =>
    request<UnifiedCompareResult>('/api/rag/unified/compare', json(body)),
  graphIndexes: () => request<{ indexes: GraphIndexInfo[] }>('/api/rag/graph/indexes'),
  graphBuild: (name: string, body?: { document_ids?: number[]; force?: boolean }) =>
    request<{ index: string; status: string; built?: number; failed?: number; build_ms?: number }>(
      `/api/rag/graph/indexes/${encodeURIComponent(name)}/build`,
      json(body ?? {}),
    ),
  graphData: (name: string, params?: { label?: string; max_depth?: number; max_nodes?: number }) => {
    const qs = new URLSearchParams()
    if (params?.label) qs.set('label', params.label)
    if (params?.max_depth != null) qs.set('max_depth', String(params.max_depth))
    if (params?.max_nodes != null) qs.set('max_nodes', String(params.max_nodes))
    const suffix = qs.toString() ? `?${qs.toString()}` : ''
    return request<GraphData>(`/api/rag/graph/indexes/${encodeURIComponent(name)}/graph${suffix}`)
  },
}

export interface GraphNodeDatum {
  id: string
  labels: string[]
  entity_type: string | null
  description: string | null
  degree: number | null
}

export interface GraphEdgeDatum {
  id: string
  source: string
  target: string
  description: string | null
  keywords: string | null
  weight: number | null
}

export interface GraphData {
  nodes: GraphNodeDatum[]
  edges: GraphEdgeDatum[]
  is_truncated: boolean
}

// ---- 风险评审（PRD 首期业务场景） ----

export interface RiskReviewRow {
  name: string
  level: 'HIGH' | 'MEDIUM' | 'INFO' | 'REVIEW_REQUIRED'
  period: string | null
  rule_hits: {
    code: string
    name: string
    level: string
    message: string | null
    matched: string[]
    facts_used: Record<string, unknown>
    then: { basis?: string; action?: string; deadline_workdays?: number }
  }[]
  evidence: { source_text: string; extraction_method: string }[]
  suggested_actions: {
    action: string | null
    deadline_workdays: number | null
    basis: string | null
    note: string
  }[]
  missing_attrs: string[]
  guarantee_exposure: { relation: string; direction: string; counterparty: string; evidence: unknown }[]
}

export interface AuditEvaluation {
  batch_id: string
  version_id: number
  instance_name: string
  rule_code: string
  status: 'hit' | 'not_hit' | 'missing_data' | 'error'
  facts_used: Record<string, unknown>
  missing_attrs: string[]
  rule_snapshot: { when: Record<string, unknown>; then: Record<string, unknown> }
  label: string | null
  created_at: string | null
}

export const riskApi = {
  review: (versionId: number) =>
    request<{
      version_id: number
      version_label: string
      n_enterprises: number
      level_counts: Record<string, number>
      enterprises: RiskReviewRow[]
      disclaimer: string
    }>(`/api/risk/review/${versionId}`),
  exposureExplain: (versionId: number, instanceId: number) =>
    request<{
      root: string | null
      statements: { impact: 'direct' | 'indirect'; counterparty: string; chain: string; text: string; evidence: { record: string | null; amount: string | null } }[]
      summary: string
    }>('/api/risk/exposure/explain', json({ version_id: versionId, instance_id: instanceId })),
  runAudit: (versionId: number, label?: string) =>
    request<{ batch_id: string; n_evaluations: number; counts: Record<string, number> }>(
      '/api/risk/audit',
      json({ version_id: versionId, label }),
    ),
  queryAudit: (params: { batch_id?: string; version_id?: number }) => {
    const q = new URLSearchParams()
    if (params.batch_id) q.set('batch_id', params.batch_id)
    if (params.version_id) q.set('version_id', String(params.version_id))
    return request<{ n: number; evaluations: AuditEvaluation[] }>(`/api/risk/audit?${q.toString()}`)
  },
}

// ---- 评估框架 Provider（V0.8） ----

export const providerApi = {
  list: () =>
    request<{
      providers: {
        provider: string
        description: string
        engine: string
        deepeval_version?: string
        judge_model?: string
      }[]
    }>('/api/eval/providers'),
}

// ---- Capability Studio（能力编排） ----

export interface CapabilityNode {
  name: string
  domain: string
  inputs: string[]
  output: string | null
  executable: boolean
  has_steps: boolean
}

export interface CapabilityGraph {
  nodes: CapabilityNode[]
  hierarchy: { child: string; parent: string }[]
  conflicts: string[]
}

export interface CapabilityPlanResult {
  source: 'deterministic' | 'llm' | 'none'
  plan?: { steps: Record<string, unknown>[]; targets: string[]; pruned: string[] } | null
  llm_reason?: string | null
  conflicts: string[]
}

export interface CapabilityRunResult {
  results: unknown[]
  trace: string[]
  conflicts: string[]
  events: { seq: number; type: string; data: unknown }[]
}

export interface CapabilityResolveFact {
  value: unknown
  source: 'instance' | 'llm_numeric'
  llm_extracted: boolean
}

export interface CapabilityResolveResult {
  goal: string
  reason: string
  facts: Record<string, CapabilityResolveFact>
  matched_instances: { instance_id: number; name: string; concept: string; external_id: string | null }[]
  unbound_ports: string[]
  conflicts: string[]
}

export const capabilityApi = {
  graph: (ontologyVersionId?: number | null) =>
    request<CapabilityGraph>(
      `/api/capabilities/graph${ontologyVersionId != null ? `?ontology_version_id=${ontologyVersionId}` : ''}`,
    ),
  plan: (body: { goal: string; facts: string[]; ontology_version_id?: number; collect?: boolean; allow_llm?: boolean }) =>
    request<CapabilityPlanResult>('/api/capabilities/plan', json(body)),
  run: (body: { goal: string; facts: Record<string, unknown>; ontology_version_id?: number; collect?: boolean }) =>
    request<CapabilityRunResult>('/api/capabilities/run', json(body)),
  resolve: (body: { text: string; ontology_version_id?: number }) =>
    request<CapabilityResolveResult>('/api/capabilities/resolve', json(body)),
}

export const evalVersionApi = {
  newVersion: (datasetId: string, body: { name?: string; cases?: unknown[] }) =>
    request<EvalDataset>(`/api/eval/datasets/${datasetId}/versions`, json(body)),
  lineage: (datasetId: string) =>
    request<{ root: string; versions: { dataset_id: string; name: string; version: number; case_count: number; experiments: number }[] }>(
      `/api/eval/datasets/${datasetId}/lineage`,
    ),
}
