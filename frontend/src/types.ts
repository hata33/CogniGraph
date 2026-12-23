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
