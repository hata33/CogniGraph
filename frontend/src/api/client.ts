/** 后端 API 客户端。失败时抛出带状态码和后端 detail 的错误。 */

import type { ChatMessage, ChatResult, DocDetail, DocSummary, LLMLog, ModelInfo } from '../types'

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
  uploadText: (filename: string, content: string) =>
    request<DocSummary>('/api/documents/text', json({ filename, content })),
  uploadFile: async (file: File) => {
    const form = new FormData()
    form.append('file', file)
    // 不能手动设 Content-Type，交给浏览器带 boundary
    return request<DocSummary>('/api/documents', { method: 'POST', body: form })
  },
}

export function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}
