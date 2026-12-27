/** 与后端 app/ 对应的类型定义（阶段 1 范围）。 */

export type DocStatus = 'uploaded' | 'parsed' | 'chunked' | 'indexed' | 'failed'

export interface DocSummary {
  id: number
  filename: string
  file_type: string
  file_size: number
  title: string | null
  status: DocStatus
  page_count: number | null
  char_count: number
  category: string | null
  tags: string[]
  chunk_count: number
  error: string | null
  created_at: string | null
  updated_at: string | null
}

export interface Chunk {
  seq: number
  content: string
  page_start: number | null
  page_end: number | null
}

export interface DocDetail extends DocSummary {
  chunks: Chunk[]
}

export interface ModelInfo {
  name: string
  provider: string
  tags: string[]
  priority: number
  available: boolean
}

export interface ChatMessage {
  role: 'system' | 'user' | 'assistant'
  content: string
}

export interface ChatResult {
  content: string
  model: string
  provider: string
  prompt_tokens: number
  completion_tokens: number
  latency_ms: number
  attempts: { model: string; ok: boolean; ms: number; error?: string }[]
}

export interface LLMLog {
  id: number
  task: string
  requested_model: string | null
  served_model: string | null
  status: 'success' | 'failed'
  prompt_tokens: number
  completion_tokens: number
  latency_ms: number
  error: string | null
  created_at: string | null
}

// ---- Agent Runtime（V0.2 / Observability） ----

export type AgentRunStatus =
  | 'running'
  | 'waiting_human'
  | 'completed'
  | 'failed'
  | 'max_iterations'
  | 'budget_exceeded'
  | 'blocked'

export interface AgentUsage {
  prompt_tokens: number
  completion_tokens: number
  llm_calls: number
  tool_calls: number
  tool_errors: number
}

export interface AgentRun {
  run_id: string
  task: string
  agent_name: string
  status: AgentRunStatus
  iteration: number
  final_content: string | null
  error: string | null
  usage: AgentUsage
  config: {
    max_iterations?: number
    token_budget?: number
    tool_allowlist?: string[] | null
    context_budget?: number
    keep_recent?: number
  }
  created_at: string | null
  updated_at: string | null
}

export interface AgentEvent {
  seq: number
  type: string
  iteration: number | null
  parent: string | null
  data: Record<string, unknown>
  duration_ms: number | null
  ts: string | null
}

export interface CheckpointInfo {
  iteration: number
  status: string
  reason: string
  created_at: string | null
}

export interface ContextSection {
  name: string
  tokens: number
  count: number
  action: string
}

export interface ContextSnapshot {
  total_tokens: number
  within_budget: boolean
  message_count: number
  tool_count: number
  tool_names: string[]
  sections: ContextSection[]
}

export interface PendingApproval {
  tool_call: { id: string; name: string; arguments: Record<string, unknown> }
}

export interface RunStateSnapshot {
  run_id: string
  messages: { role: string; content: string | null; tool_calls?: unknown[]; tool_call_id?: string }[]
  scratchpad: Record<string, unknown>
  iteration: number
  status: string
  pending_approval: PendingApproval | null
  usage: AgentUsage
  context_snapshots: Record<string, ContextSnapshot>
}

// ---- Evaluation Lab（V0.7） ----

export interface EvalCase {
  id: string
  input: unknown
  expected: unknown
  tags?: string[]
  metadata?: Record<string, unknown>
}

export interface EvalDataset {
  dataset_id: string
  name: string
  kind: string
  description: string
  tags?: string[]
  cases: EvalCase[]
  case_count?: number
  created_at?: string | null
}

export interface EvalScore {
  evaluator: string
  value: number
  detail: Record<string, unknown>
  passed: boolean | null
}

export type EvaluationStatus = 'passed' | 'failed' | 'partial' | 'skipped' | 'error'

export interface EvaluationRates {
  protocol?: string
  valid_pass_rate?: number | null
  eval_coverage?: number
  status_counts?: Record<EvaluationStatus, number>
}

export interface CaseResult {
  status?: EvaluationStatus
  case_id: string
  output: unknown
  scores: EvalScore[]
  passed: boolean
  attribution: { category: string; reason: string; confidence: number } | null
  latency_ms: number
  error: string | null
  human_passed?: boolean | null
  human_by?: string
  human_note?: string
}

export interface EvalExperimentSummary extends EvaluationRates {
  experiment_id: string
  dataset_id: string
  label: string
  target_type: string
  n_cases: number
  pass_rate: number
  mean_score: number
  created_at: string
}

export interface EvalExperimentDetail extends EvalExperimentSummary {
  config: Record<string, unknown>
  result: EvaluationRates & {
    n_cases: number
    n_passed: number
    pass_rate: number
    mean_score: number
    per_evaluator: Record<string, number>
    per_tag: Record<string, { pass_rate: number; mean_score: number; n: number }>
    attribution_counts: Record<string, number>
    latency_p50_ms: number
    latency_p95_ms: number
    human_pass_rate?: number | null
    human_reviewed?: number
    case_results: CaseResult[]
  }
}

export interface CompareRow extends EvaluationRates {
  dataset_id: string
  label: string
  experiment_id: string
  pass_rate: number
  mean_score: number
  p95_ms: number
  top_attribution: string
  pass_rate_gap: number | null
  mean_score_gap: number | null
}

export interface CompareResult {
  rows: CompareRow[]
  best: string | null
  per_evaluator: Record<string, Record<string, number | null>>
  n_experiments: number
}

export interface EvaluatorInfo {
  type: string
  desc: string
}

// ---- Ontology Studio（阶段 2） ----

export interface OntologyInfo {
  id: number
  name: string
  slug: string
  description: string | null
  domain: string | null
  published_version_id: number | null
  published_label: string | null
  draft_version_id: number | null
  draft_label: string | null
}

export interface OntologyVersion {
  id: number
  ontology_id: number
  version_label: string
  status: 'draft' | 'published' | 'archived'
  parent_version_id: number | null
  counts?: { concepts: number; relations: number; rules: number; capabilities: number; instances: number }
}

export interface OntologyAttribute {
  id: number
  slug: string
  name: string
  datatype: string
  unit: string | null
  required: boolean
  enum_values: unknown[] | null
}

export interface ConceptDetail {
  id: number
  slug: string
  name: string
  kind: string
  description: string | null
  parent_id: number | null
  attributes: OntologyAttribute[]
  terms: { id: number; term: string; kind: string; scope_note: string | null }[]
}

export interface RelationDetail {
  id: number
  slug: string
  name: string
  kind: string
  domain_id: number | null
  range_id: number | null
  confidence: number | null
  min_cardinality: number
  max_cardinality: number | null
}

export interface RuleDetail {
  id: number
  slug: string
  code: string
  name: string
  when: Record<string, unknown>
  then: Record<string, unknown>
  scope: Record<string, unknown>
  priority: number
  enabled: boolean
}

export interface CapabilityDetail {
  id: number
  slug: string
  name: string
  description: string | null
  steps: { id: string; uses: string; with?: Record<string, unknown> }[]
  depends_on_rules: string[]
}

export interface EvidenceInfo {
  id: number
  document_id: number | null
  page_number: number | null
  source_text: string
  extraction_method: string
  confidence: number | null
  review_status: string
}

export interface ValidationIssue {
  code: string
  message: string
  path: string
  severity: string
}


export interface VersionDetail {
  id: number
  ontology_id: number
  version_label: string
  status: string
  counts?: Record<string, number>
  concepts: ConceptDetail[]
  relations: RelationDetail[]
  rules: RuleDetail[]
  capabilities: CapabilityDetail[]
  constraints: unknown[]
  instances: unknown[]
}


// ---- RAG Playground（V0.3） ----

export interface RagHit {
  chunk_id: number
  document_id: number
  filename: string
  content: string
  score: number
  page_start: number | null
  page_end: number | null
  sources: string[]
  rank_scores: Record<string, number>
  has_parent?: boolean
}

export interface RagSearchResult {
  query: string
  hits: RagHit[]
  trace: { query: string; rewritten: string[]; mode: string; bm25_candidates: number; vector_candidates: number; fused: number; reranked: boolean; returned: number }
  context?: string
  citations?: Record<string, unknown>[]
}

export interface RagCompareResult {
  query: string
  results: Record<string, { hits: RagHit[]; trace: Record<string, unknown> }>
  overlap: Record<string, number>
}

export interface InstanceDetail {
  id: number
  concept_id: number
  external_id: string | null
  name: string
  attributes: Record<string, unknown>
  valid_from: string | null
  valid_to: string | null
}

export interface ExtractReport {
  ontology_id: number
  version_id: number
  created: Record<string, string[]>
  skipped: { kind: string; name: string; reason: string }[]
  evidence_count: number
  model: string
}

// ---- V0.8 统一检索 / 图谱索引 / 评估 Provider ----

export interface UnifiedHit {
  content: string
  source: string | null
  score: number | null
  chunk_id: number | null
  document_id: number | null
  rank_scores: Record<string, number>
  reference_id: string | null
}

export interface UnifiedSearchResult {
  query: string
  provider: string
  mode: string
  hits: UnifiedHit[]
  context: string | null
  answer: string | null
  sources: string[]
  entities: { entity_name: string; entity_type: string; description: string; file_path: string }[] | null
  relations: { src_id: string; tgt_id: string; description: string; keywords: string }[] | null
  latency_ms: number
  trace: Record<string, unknown>
  warnings: string[]
}

export interface UnifiedCompareResult {
  query: string
  results: Record<string, UnifiedSearchResult>
  native_overlap: Record<string, number>
}

export interface GraphIndexInfo {
  name: string
  status: 'pending' | 'building' | 'ready' | 'failed'
  generation: number
  embedder: string | null
  embedding_dim: number | null
  doc_count: number
  documents: Record<string, number> | null
  error: string | null
  build_ms: number | null
  build_started_at: string | null
  build_finished_at: string | null
}

export interface EvalProviderInfo {
  provider: string
  description: string
  engine: string
  deepeval_version?: string
  judge_model?: string
}
