/**
 * 实体类型彩色徽章 + 可折叠图例卡（LightRAG 语法）。
 * 颜色来自 theme/index.ts 的 entityColor（固定色板 + 扩展分配）。
 */

import { Card, Collapse, Tag, theme } from 'antd'
import { useMemo } from 'react'

import { entityColor } from '../theme'

interface EntityTagProps {
  type: string | undefined | null
  name?: string
}

export function EntityTag({ type, name }: EntityTagProps) {
  const color = entityColor(type)
  const label = name ?? type ?? '—'
  return (
    <Tag style={{ borderColor: color, color, background: 'transparent' }} bordered>
      {label}
    </Tag>
  )
}

interface LegendCardProps {
  /** 页面出现的实体类型 → 数量（决定图例条目与顺序） */
  typeCounts: Record<string, number>
  /** 类型显示名映射（i18n 译名），缺省显示原始类型 */
  labels?: Record<string, string>
  /** 图例标题 */
  legendTitle?: string
  defaultOpen?: boolean
}

export function GraphLegendCard({ typeCounts, labels, legendTitle, defaultOpen = false }: LegendCardProps) {
  const {
    token: { colorTextSecondary },
  } = theme.useToken()

  const items = useMemo(() => {
    const entries = Object.entries(typeCounts).filter(([, n]) => n > 0)
    entries.sort((a, b) => b[1] - a[1])
    return entries
  }, [typeCounts])

  if (items.length === 0) return null

  return (
    <Card size="small" styles={{ body: { padding: 0 } }}>
      <Collapse
        ghost
        defaultActiveKey={defaultOpen ? ['legend'] : []}
        items={[
          {
            key: 'legend',
            label: (
              <span style={{ fontSize: 13, fontWeight: 600 }}>
                {legendTitle ?? 'Legend'}
              </span>
            ),
            children: (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6, maxHeight: 220, overflowY: 'auto' }}>
                {items.map(([type, count]) => (
                  <div key={type} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span
                      style={{
                        width: 14,
                        height: 14,
                        borderRadius: '50%',
                        background: entityColor(type),
                        flexShrink: 0,
                      }}
                    />
                    <span style={{ fontSize: 12 }}>{labels?.[type] ?? type}</span>
                    <span style={{ fontSize: 12, color: colorTextSecondary, marginLeft: 'auto' }}>{count}</span>
                  </div>
                ))}
              </div>
            ),
          },
        ]}
      />
    </Card>
  )
}

export { entityColor }
