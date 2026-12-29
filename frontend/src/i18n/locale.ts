/**
 * 轻量 i18n：中英双语字典 + zustand locale + localStorage 持久化。
 *
 * 设计取舍（不引入 i18next）：
 * - 项目规模（9 页面、300+ 字符串）用扁平 key 字典足够，避免 60KB 依赖
 * - 字典按页面命名空间组织（risk.* / dashboard.*），缺失 key 时回退中文原文
 * - antd 组件文案通过 ConfigProvider locale 联动（App.tsx 消费）
 */

import { create } from 'zustand'

export type Locale = 'zh' | 'en'

const STORAGE_KEY = 'cognigraph-locale'

function initialLocale(): Locale {
  const saved = localStorage.getItem(STORAGE_KEY)
  if (saved === 'zh' || saved === 'en') return saved
  return navigator.language.startsWith('zh') ? 'zh' : 'en'
}

interface LocaleState {
  locale: Locale
  setLocale: (l: Locale) => void
}

export const useLocaleStore = create<LocaleState>((set) => ({
  locale: initialLocale(),
  setLocale: (locale) => {
    localStorage.setItem(STORAGE_KEY, locale)
    set({ locale })
  },
}))
