/**
 * 280px 固定宽可滚动设置侧卡（LightRAG QuerySettings 容器语法）。
 * 用法：<SettingsSideCard title={...}>{设置表单}</SettingsSideCard>
 * 外层布局用 display:flex 时侧卡固定宽度、主区 flex:1。
 */

import { Card, theme } from 'antd'
import type { ReactNode } from 'react'

interface Props {
  title: string
  extra?: ReactNode
  children: ReactNode
  /** 覆盖固定宽度 */
  width?: number
}

export default function SettingsSideCard({ title, extra, children, width = 280 }: Props) {
  const {
    token: { colorBorderSecondary },
  } = theme.useToken()
  return (
    <Card
      size="small"
      title={
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <span style={{ fontSize: 13, fontWeight: 600 }}>{title}</span>
          {extra}
        </div>
      }
      style={{
        width,
        flexShrink: 0,
        borderRight: `1px solid ${colorBorderSecondary}`,
        alignSelf: 'stretch',
      }}
      styles={{ body: { padding: '12px 16px', overflowY: 'auto' } }}
    >
      {children}
    </Card>
  )
}
