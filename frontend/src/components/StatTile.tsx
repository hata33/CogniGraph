/**
 * 大数字 KPI 瓦片（DeepEval 风格）：值 + 标签 + 可选后缀/状态色。
 */

import { Card, Typography, theme } from 'antd'
import type { ReactNode } from 'react'

interface Props {
  label: string
  value: ReactNode
  suffix?: string
  /** 语义状态色：success/warning/error；缺省用前景色 */
  tone?: 'default' | 'success' | 'warning' | 'error'
}

const TONE_BY_KEY = {
  default: 'colorText',
  success: 'colorSuccess',
  warning: 'colorWarning',
  error: 'colorError',
} as const

export default function StatTile({ label, value, suffix, tone = 'default' }: Props) {
  const {
    token: { [TONE_BY_KEY[tone]]: valueColor, colorTextSecondary },
  } = theme.useToken()
  return (
    <Card size="small" styles={{ body: { padding: '14px 16px' } }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {label}
      </Typography.Text>
      <div style={{ marginTop: 4 }}>
        <span style={{ fontSize: 28, fontWeight: 600, color: valueColor, lineHeight: 1.2 }}>{value}</span>
        {suffix && (
          <span style={{ fontSize: 13, color: colorTextSecondary, marginLeft: 4 }}>{suffix}</span>
        )}
      </div>
    </Card>
  )
}
