/**
 * 设计 token：参考 LightRAG WebUI（shadcn zinc 中性色 + 近黑主色）换算为 antd token。
 *
 * - 亮色：zinc 中性色系、主色近黑 #18181b（LightRAG primary hsl(240 5.9% 10%)）
 * - 暗色：背景 #09090b（zinc-950）、主色翻转为近白 #fafafa、表面 #18181b / #27272a
 * - 圆角 9px 对应 LightRAG --radius: 0.6rem
 * - ENTITY_COLORS 取自 LightRAG webui utils/graphColor.ts 的实体类型固定色板
 */

import { theme as antdTheme, type ThemeConfig } from 'antd'

export type ThemeMode = 'light' | 'dark'

export const ENTITY_COLORS: Record<string, string> = {
  person: '#4169E1',
  creature: '#bd7ebe',
  organization: '#00cc00',
  location: '#cf6d17',
  event: '#00bfa0',
  concept: '#e3493b',
  method: '#b71c1c',
  content: '#0f558a',
  data: '#0000ff',
  artifact: '#4421af',
  naturalobject: '#b2e061',
  other: '#f4d371',
  unknown: '#b0b0b0',
}

// 未命中已知类型时按顺序分配的扩展色（同 LightRAG 扩展色板）
export const EXTENDED_COLORS = [
  '#84a3e1', '#00CED1', '#ff99cc', '#6ef7b3', '#e07a5f',
  '#6b7bd6', '#f2a65a', '#59a14f', '#76b7b2', '#d4a017', '#9c6ade',
]

const EXTENDED_ASSIGNMENTS: Record<string, string> = {}
let extendedCursor = 0

/** 归一化实体类型（小写去空格），返回固定色板或扩展色板中的颜色 */
export function entityColor(rawType: string | undefined | null): string {
  if (!rawType) return ENTITY_COLORS.unknown
  const t = rawType.trim().toLowerCase()
  if (ENTITY_COLORS[t]) return ENTITY_COLORS[t]
  if (!EXTENDED_ASSIGNMENTS[t]) {
    EXTENDED_ASSIGNMENTS[t] = EXTENDED_COLORS[extendedCursor % EXTENDED_COLORS.length]
    extendedCursor += 1
  }
  return EXTENDED_ASSIGNMENTS[t]
}

const lightTheme: ThemeConfig = {
  algorithm: antdTheme.defaultAlgorithm,
  token: {
    colorPrimary: '#18181b',
    colorInfo: '#18181b',
    colorSuccess: '#16a34a',
    colorWarning: '#d97706',
    colorError: '#b91c1c',
    colorBgLayout: '#f4f4f5',
    colorBgContainer: '#ffffff',
    colorText: '#09090b',
    colorTextSecondary: '#71717a',
    colorBorder: '#e4e4e7',
    colorBorderSecondary: '#f4f4f5',
    borderRadius: 9,
    wireframe: false,
  },
}

const darkTheme: ThemeConfig = {
  algorithm: antdTheme.darkAlgorithm,
  token: {
    colorPrimary: '#fafafa',
    colorInfo: '#fafafa',
    colorSuccess: '#4ade80',
    colorWarning: '#fbbf24',
    colorError: '#f87171',
    colorBgLayout: '#09090b',
    colorBgContainer: '#18181b',
    colorBgElevated: '#27272a',
    colorText: '#fafafa',
    colorTextSecondary: '#a1a1aa',
    colorBorder: '#27272a',
    colorBorderSecondary: '#18181b',
    borderRadius: 9,
    wireframe: false,
  },
}

export function themeConfigFor(mode: ThemeMode): ThemeConfig {
  return mode === 'dark' ? darkTheme : lightTheme
}
