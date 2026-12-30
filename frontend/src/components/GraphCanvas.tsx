/**
 * sigma.js WebGL 知识图谱画布（LightRAG WebUI 同款方案）：
 * - graphology Graph + ForceAtlas2 布局
 * - 实体类型固定色板着色（theme/entityColor）
 * - 边粗细 ∝ sqrt(weight)，主题感知边色
 * - 类型筛选、缩放/居中控件、节点点击详情、图例（GraphLegendCard）
 *
 * 数据来自 ragApi.graphData（后端 /api/rag/graph/indexes/{name}/graph）。
 */

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Graph from 'graphology'
import forceAtlas2 from 'graphology-layout-forceatlas2'
import circular from 'graphology-layout/circular'
import Sigma from 'sigma'
import { Button, Card, Empty, Input, Space, Spin, Tag, Typography, theme } from 'antd'
import {
  AimOutlined,
  RedoOutlined,
  ZoomInOutlined,
  ZoomOutOutlined,
  ExpandOutlined,
} from '@ant-design/icons'

import type { GraphData, GraphNodeDatum } from '../api/client'
import { useT } from '../i18n'
import { useThemeStore } from '../stores/useThemeStore'
import { entityColor } from '../theme'
import { GraphLegendCard } from './EntityTag'

interface SelectedNode extends GraphNodeDatum {
  neighbors: string[]
}

interface Props {
  data: GraphData | null
  loading?: boolean
  error?: string | null
  /** 局部展开：按实体名查询（空 = 全图） */
  onLabelSearch?: (label: string) => void
  height?: number
}

export default function GraphCanvas({ data, loading, error, onLabelSearch, height = 560 }: Props) {
  const { t } = useT()
  const mode = useThemeStore((s) => s.mode)
  const containerRef = useRef<HTMLDivElement>(null)
  const sigmaRef = useRef<Sigma | null>(null)
  const fa2RafRef = useRef<number>(0)
  const [selected, setSelected] = useState<SelectedNode | null>(null)
  const [hiddenTypes, setHiddenTypes] = useState<Set<string>>(new Set())
  const [labelInput, setLabelInput] = useState('')

  const {
    token: { colorBgContainer, colorBorderSecondary, colorPrimary, colorFillSecondary },
  } = theme.useToken()

  const nodeType = useCallback((n: GraphNodeDatum): string => {
    if (n.entity_type) return n.entity_type.toLowerCase()
    return n.labels.find((l) => l !== n.id)?.toLowerCase() ?? 'unknown'
  }, [])

  // ---- 构图（data / 类型筛选 / 主题变化时重建）----
  const graph = useMemo(() => {
    const g = new Graph({ multi: false, type: 'undirected' })
    if (!data) return g
    const visible = (n: GraphNodeDatum) => !hiddenTypes.has(nodeType(n))
    const kept = new Set<string>()
    for (const n of data.nodes) {
      if (visible(n) && !g.hasNode(n.id)) {
        kept.add(n.id)
        g.addNode(n.id, {
          label: n.labels[0] ?? n.id,
          size: 4 + Math.sqrt(Math.max(0, n.degree ?? 1)) * 2,
          color: entityColor(nodeType(n)),
          x: 0,
          y: 0,
          nodeData: n,
        })
      }
    }
    for (const e of data.edges) {
      if (kept.has(e.source) && kept.has(e.target) && !g.hasEdge(e.source, e.target)) {
        g.addEdge(e.source, e.target, {
          size: 1 + Math.sqrt(Math.max(0, e.weight ?? 1)),
          // 主题感知边色由 sigma settings 在渲染时覆盖
          hiddenLabel: true,
          weight: e.weight ?? 1,
        })
      }
    }
    circular.assign(g)
    if (g.order > 0) {
      forceAtlas2.assign(g, {
        iterations: Math.min(200, 50 + g.order),
        settings: { gravity: 1, scalingRatio: 8, barnesHutOptimize: g.order > 2000 },
      })
    }
    return g
  }, [data, hiddenTypes, nodeType])

  // ---- sigma 实例（graph / 主题变化时重建）----
  useEffect(() => {
    if (!containerRef.current || graph.order === 0) return
    const sigma = new Sigma(graph, containerRef.current, {
      settings: {
        labelRenderedSizeThreshold: 8,
        minCameraRatio: 0.1,
        maxCameraRatio: 10,
        // size 用屏幕像素而非图坐标单位：小图（2-3 节点）autoRescale 放大时节点不会被画成巨块
        itemSizesReference: 'screen',
      },
      nodeReducer: (node, attrs) => {
        const res = { ...attrs }
        if (selected) {
          if (node === selected.id) {
            res.highlighted = true
            res.zIndex = 10
          } else if (!selected.neighbors.includes(node)) {
            res.color = colorFillSecondary
            res.label = null
            res.zIndex = 0
          }
        }
        return res
      },
      edgeReducer: (_edge, attrs) => {
        const res = { ...attrs, color: mode === 'dark' ? '#3f3f46' : '#d4d4d8' }
        if (selected && graph.source(_edge) !== selected.id && graph.target(_edge) !== selected.id) {
          res.visibility = 'hidden'
        }
        return res
      },
    })
    sigmaRef.current = sigma

    // 持续 FA2 迭代（小图）
    let iterations = 0
    const tick = () => {
      forceAtlas2.assign(graph, { iterations: 1, settings: { gravity: 1, scalingRatio: 8 } })
      iterations += 1
      if (iterations < 300) fa2RafRef.current = requestAnimationFrame(tick)
    }
    if (graph.order <= 300) fa2RafRef.current = requestAnimationFrame(tick)

    sigma.on('clickNode', ({ node }) => {
      const nd = graph.getNodeAttribute(node, 'nodeData') as GraphNodeDatum
      setSelected({ ...nd, neighbors: graph.neighbors(node) })
    })
    sigma.on('clickStage', () => setSelected(null))

    return () => {
      cancelAnimationFrame(fa2RafRef.current)
      sigma.kill()
      sigmaRef.current = null
    }
  }, [graph, mode, selected, colorBgContainer, colorPrimary, colorFillSecondary])

  useEffect(() => setSelected(null), [data])

  const typeCounts = useMemo(() => {
    const counts: Record<string, number> = {}
    if (data) for (const n of data.nodes) counts[nodeType(n)] = (counts[nodeType(n)] ?? 0) + 1
    return counts
  }, [data, nodeType])

  const toggleType = (type: string) => {
    setHiddenTypes((prev) => {
      const next = new Set(prev)
      if (next.has(type)) next.delete(type)
      else next.add(type)
      return next
    })
  }

  const camera = () => sigmaRef.current?.getCamera()

  if (loading) {
    return (
      <div style={{ display: 'flex', justifyContent: 'center', padding: 48 }}>
        <Spin />
      </div>
    )
  }
  if (error) {
    return <Empty description={error} />
  }
  if (!data || data.nodes.length === 0) {
    return <Empty description={t('graph.empty')} />
  }

  return (
    <div>
      {/* 工具行：局部搜索 + 类型筛选 chips + 缩放控件 */}
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', marginBottom: 8 }}>
        {onLabelSearch && (
          <Space.Compact size="small">
            <Input
              size="small"
              value={labelInput}
              onChange={(e) => setLabelInput(e.target.value)}
              placeholder={t('graph.searchPlaceholder')}
              onPressEnter={() => onLabelSearch(labelInput.trim())}
              style={{ width: 180 }}
            />
            <Button size="small" icon={<AimOutlined />} onClick={() => onLabelSearch(labelInput.trim())}>
              {t('graph.focus')}
            </Button>
            <Button size="small" icon={<RedoOutlined />} onClick={() => onLabelSearch('')} title={t('graph.reset')} />
          </Space.Compact>
        )}
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, flex: 1 }}>
          {Object.entries(typeCounts)
            .sort((a, b) => b[1] - a[1])
            .map(([type, count]) => (
              <Tag.CheckableTag
                key={type}
                checked={!hiddenTypes.has(type)}
                onChange={() => toggleType(type)}
                style={
                  hiddenTypes.has(type)
                    ? undefined
                    : { color: entityColor(type), borderColor: entityColor(type) }
                }
              >
                {type} ({count})
              </Tag.CheckableTag>
            ))}
        </div>
        <Space.Compact size="small">
          <Button size="small" icon={<ZoomInOutlined />} onClick={() => void camera()?.zoomIn()} />
          <Button size="small" icon={<ZoomOutOutlined />} onClick={() => void camera()?.zoomOut()} />
          <Button size="small" icon={<ExpandOutlined />} onClick={() => void camera()?.reset()} />
        </Space.Compact>
      </div>

      {/* 画布 + 图例 + 节点详情 */}
      <div style={{ display: 'flex', gap: 8, alignItems: 'stretch' }}>
        <div
          ref={containerRef}
          style={{
            flex: 1,
            height,
            background: colorBgContainer,
            border: `1px solid ${colorBorderSecondary}`,
            borderRadius: 9,
            overflow: 'hidden',
            position: 'relative',
          }}
        />
        <div style={{ width: 200, display: 'flex', flexDirection: 'column', gap: 8, flexShrink: 0 }}>
          <GraphLegendCard typeCounts={typeCounts} legendTitle={t('rag.legendTitle')} defaultOpen />
          {selected && (
            <Card size="small" title={<Typography.Text ellipsis>{selected.labels[0] ?? selected.id}</Typography.Text>}>
              {selected.entity_type && (
                <Tag bordered style={{ color: entityColor(selected.entity_type), borderColor: entityColor(selected.entity_type) }}>
                  {selected.entity_type}
                </Tag>
              )}
              <Typography.Paragraph style={{ fontSize: 12, marginTop: 8 }} ellipsis={{ rows: 8, expandable: true }}>
                {selected.description ?? '—'}
              </Typography.Paragraph>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {t('graph.neighbors')}: {selected.neighbors.length}
              </Typography.Text>
            </Card>
          )}
        </div>
      </div>
      {data.is_truncated && (
        <Typography.Text type="secondary" style={{ fontSize: 12, marginTop: 4, display: 'block' }}>
          {t('graph.truncated')}
        </Typography.Text>
      )}
    </div>
  )
}
