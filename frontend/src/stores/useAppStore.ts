import { create } from 'zustand'

import { api } from '../api/client'
import type { ModelInfo } from '../types'

/** 全局基础数据：模型列表与健康状态。文档列表由知识库页面自行管理。 */

interface AppState {
  healthy: boolean | null
  models: ModelInfo[]
  modelsError: string | null
  checkHealth: () => Promise<void>
  loadModels: () => Promise<void>
}

export const useAppStore = create<AppState>((set) => ({
  healthy: null,
  models: [],
  modelsError: null,

  checkHealth: async () => {
    try {
      await api.health()
      set({ healthy: true })
    } catch {
      set({ healthy: false })
    }
  },

  loadModels: async () => {
    try {
      const { models } = await api.models()
      set({ models, modelsError: null })
    } catch (e) {
      set({ models: [], modelsError: e instanceof Error ? e.message : String(e) })
    }
  },
}))
