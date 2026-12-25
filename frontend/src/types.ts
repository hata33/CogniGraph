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
