/**
 * 统一状态徽章：把后端各种状态字符串映射为 antd Badge 语义色。
 * 未识别状态按 default（灰）处理，不猜颜色。
 */

import { Badge } from 'antd'

export type BadgeTone = 'success' | 'processing' | 'error' | 'warning' | 'default'

/** 已知状态词 → 语义色；其余 default。大小写不敏感。 */
const STATUS_TONES: Record<string, BadgeTone> = {
  // 文档/索引
  completed: 'success', complete: 'success', done: 'success', indexed: 'success', ready: 'success',
  ok: 'success', passed: 'success', pass: 'success', success: 'success', healthy: 'success', active: 'success',
  pending: 'default', queued: 'default', unknown: 'default',
  processing: 'processing', processing_chunks: 'processing', running: 'processing', indexing: 'processing',
  in_progress: 'processing', parsing: 'processing', building: 'processing',
  failed: 'error', error: 'error', fail: 'error', unhealthy: 'error', dead: 'error',
  paused: 'warning', warning: 'warning', partial: 'warning', degraded: 'warning', waiting_approval: 'warning',
}

export function statusTone(status: string | undefined | null): BadgeTone {
  if (!status) return 'default'
  return STATUS_TONES[status.trim().toLowerCase()] ?? 'default'
}

interface Props {
  status: string | undefined | null
  /** 覆盖显示文本；缺省显示原始 status */
  text?: string
}

export default function StatusBadge({ status, text }: Props) {
  return <Badge status={statusTone(status)} text={text ?? status ?? '—'} />
}
