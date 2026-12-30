/**
 * 主题模式 store：'light' | 'dark'，localStorage 持久化（仿 useLocaleStore）。
 * 默认跟随系统 prefers-color-scheme。
 */

import { create } from 'zustand'

import type { ThemeMode } from '../theme'

const STORAGE_KEY = 'cognigraph-theme'

function initialMode(): ThemeMode {
  const saved = localStorage.getItem(STORAGE_KEY)
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

interface ThemeState {
  mode: ThemeMode
  toggleMode: () => void
}

export const useThemeStore = create<ThemeState>((set, get) => ({
  mode: initialMode(),
  toggleMode: () => {
    const mode: ThemeMode = get().mode === 'dark' ? 'light' : 'dark'
    localStorage.setItem(STORAGE_KEY, mode)
    set({ mode })
  },
}))
