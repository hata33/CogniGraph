/**
 * useT：翻译 hook。t('risk.col.enterprise') → 当前语言文案；
 * 带参数：t('risk.suggestion.deadline', { n: 10 })。
 * key 缺失时回退中文原文（开发期发现漏译的信号，不静默丢字）。
 */

import { useCallback } from 'react'

import { en } from './en'
import { zh } from './zh'
import { useLocaleStore, type Locale } from './locale'

export type { Locale }
export { useLocaleStore }

const dicts: Record<Locale, Record<string, string>> = { zh: { ...zh }, en: { ...en } }

export function useT() {
  const locale = useLocaleStore((s) => s.locale)

  const t = useCallback(
    (key: string, params?: Record<string, string | number>) => {
      const text = dicts[locale][key] ?? (zh as Record<string, string>)[key] ?? key
      if (!params) return text
      return text.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name] ?? `{${name}}`))
    },
    [locale],
  )

  return { t, locale }
}
