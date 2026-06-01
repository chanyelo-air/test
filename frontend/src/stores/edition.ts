import { defineStore } from 'pinia'
import { authApi, type EditionInfo } from '@/api'

const DEFAULT_EDITION: EditionInfo = {
  edition: 'commercial',
  label: '商业版',
  features: {},
}

export const useEditionStore = defineStore('edition', {
  state: () => ({
    info: { ...DEFAULT_EDITION } as EditionInfo,
    loaded: false,
  }),
  getters: {
    isCommercial: (state) => state.info.edition !== 'opensource' && state.info.edition !== 'oss' && state.info.edition !== 'community',
    isOpenSource: (state) => !state.info.edition || ['opensource', 'oss', 'community'].includes(state.info.edition),
    label: (state) => state.info.label,
  },
  actions: {
    hasFeature(name: string) {
      if (this.isCommercial) return true
      if (!(name in this.info.features)) return true
      return this.info.features[name] === true
    },
    async load() {
      if (this.loaded) return
      try {
        const { data } = await authApi.edition()
        this.info = data
      } catch {
        this.info = { ...DEFAULT_EDITION }
      } finally {
        this.loaded = true
      }
    },
  },
})
