import { defineStore } from 'pinia'
import { api } from '../api/client'
import type { Meta } from '../api/types'

/** 全局常量（分类/来源/步骤/模式）：只在首次使用时拉取一次。 */
export const useMetaStore = defineStore('meta', {
  state: (): { meta: Meta | null } => ({ meta: null }),
  getters: {
    loaded: (state) => state.meta !== null,
    jobSteps: (state) => state.meta?.job_steps ?? [],
    categories: (state) => state.meta?.categories ?? [],
    sourceTypes: (state) => state.meta?.source_types ?? [],
    generationModes: (state) => state.meta?.generation_modes ?? [],
  },
  actions: {
    async ensure() {
      if (!this.meta) {
        this.meta = await api.get<Meta>('/api/v1/meta')
      }
    },
    categoryLabel(key: string | null | undefined): string {
      return this.meta?.categories.find((c) => c.key === key)?.label ?? key ?? ''
    },
    sourceTypeLabel(key: string | null | undefined): string {
      return this.meta?.source_types.find((s) => s.key === key)?.label ?? key ?? ''
    },
    modeLabel(key: string | null | undefined): string {
      return this.meta?.generation_modes.find((m) => m.key === key)?.label ?? key ?? ''
    },
    stepIndex(step: string | null | undefined): number {
      const idx = this.jobSteps.findIndex((s) => s.key === step)
      return idx >= 0 ? idx : 0
    },
  },
})
