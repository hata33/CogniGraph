/**
 * 页头：标题 + 描述 + 右侧操作区，统一每页顶部结构。
 */

import { Typography } from 'antd'
import type { ReactNode } from 'react'

interface Props {
  title: string
  description?: string
  extra?: ReactNode
}

export default function PageHeader({ title, description, extra }: Props) {
  return (
    <div
      style={{
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'flex-start',
        gap: 16,
        marginBottom: 20,
      }}
    >
      <div>
        <Typography.Title level={3} style={{ marginTop: 0, marginBottom: description ? 4 : 0 }}>
          {title}
        </Typography.Title>
        {description && (
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            {description}
          </Typography.Text>
        )}
      </div>
      {extra && <div style={{ display: 'flex', gap: 8, flexShrink: 0 }}>{extra}</div>}
    </div>
  )
}
