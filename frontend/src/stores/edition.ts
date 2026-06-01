import { defineStore } from 'pinia'

/** 统一版本：所有功能始终可用，保留 store 以兼容现有组件。 */
export const useEditionStore = defineStore('edition', {
  state: () => ({
    loaded: true,
  }),
  getters: {
    isCommercial: () => true,
    isOpenSource: () => false,
    label: () => 'OpsPlatform',
  },
  actions: {
    hasFeature(_name: string) {
      return true
    },
    async load() {
      this.loaded = true
    },
  },
})
