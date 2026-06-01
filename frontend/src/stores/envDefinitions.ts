import { defineStore } from 'pinia'
import { settingsApi, type EnvDefinition } from '@/api'

const DEFAULTS: EnvDefinition[] = [
  { code: 'dev', label: '开发' },
  { code: 'test', label: '测试' },
  { code: 'prod', label: '生产' },
]

export const useEnvDefinitionsStore = defineStore('envDefinitions', {
  state: (): { items: EnvDefinition[]; loaded: boolean; fetchOk: boolean } => ({
    items: [...DEFAULTS],
    loaded: false,
    fetchOk: false,
  }),
  getters: {
    labelMap(state): Record<string, string> {
      const map: Record<string, string> = {}
      for (const item of state.items) {
        map[item.code] = item.label
      }
      return map
    },
    codes(state): string[] {
      return state.items.map((item) => item.code)
    },
  },
  actions: {
    apply(items: EnvDefinition[]) {
      this.items = items.length ? items : [...DEFAULTS]
    },
    displayName(code: string) {
      return this.labelMap[code] || code
    },
    async load() {
      try {
        const { data } = await settingsApi.getEnvDefinitions()
        this.apply(data)
        this.fetchOk = true
      } catch (err) {
        console.warn('[envDefinitions] 加载环境定义失败，使用默认值', err)
        if (!this.fetchOk) this.apply(DEFAULTS)
      } finally {
        this.loaded = true
      }
    },
  },
})
