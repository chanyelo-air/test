import { defineStore } from 'pinia'
import type { TerminalHost } from '@/utils/terminal'

export interface TerminalTab {
  tabId: string
  host: TerminalHost
  label: string
}

function createTabId(): string {
  return `tab-${Date.now()}-${Math.random().toString(36).slice(2, 9)}`
}

export const useTerminalStore = defineStore('terminal', {
  state: () => ({
    tabs: [] as TerminalTab[],
    activeTabId: null as string | null,
  }),
  getters: {
    activeTab(state): TerminalTab | undefined {
      return state.tabs.find((t) => t.tabId === state.activeTabId)
    },
    activeHost(): TerminalHost | undefined {
      return this.activeTab?.host
    },
    activeHostId(): number | null {
      return this.activeTab?.host.id ?? null
    },
    connectedHostIds(state): number[] {
      return [...new Set(state.tabs.map((t) => t.host.id))]
    },
    uniqueHosts(state): TerminalHost[] {
      const seen = new Set<number>()
      const hosts: TerminalHost[] = []
      for (const tab of state.tabs) {
        if (!seen.has(tab.host.id)) {
          seen.add(tab.host.id)
          hosts.push(tab.host)
        }
      }
      return hosts
    },
  },
  actions: {
    openHost(host: TerminalHost, options?: { forceNew?: boolean }) {
      if (!options?.forceNew) {
        const existing = this.tabs.find((t) => t.host.id === host.id)
        if (existing) {
          this.activeTabId = existing.tabId
          return existing.tabId
        }
      }
      const sameHostCount = this.tabs.filter((t) => t.host.id === host.id).length
      const label = sameHostCount > 0 ? `${host.name} (${sameHostCount + 1})` : host.name
      const tab: TerminalTab = {
        tabId: createTabId(),
        host: { ...host },
        label,
      }
      this.tabs.push(tab)
      this.activeTabId = tab.tabId
      return tab.tabId
    },
    focusHost(hostId: number) {
      const active = this.activeTabId
        ? this.tabs.find((t) => t.tabId === this.activeTabId && t.host.id === hostId)
        : undefined
      const tab = active ?? this.tabs.find((t) => t.host.id === hostId)
      if (tab) {
        this.activeTabId = tab.tabId
        return tab.tabId
      }
      return null
    },
    setActive(tabId: string) {
      if (this.tabs.some((t) => t.tabId === tabId)) {
        this.activeTabId = tabId
      }
    },
    closeTab(tabId: string) {
      const idx = this.tabs.findIndex((t) => t.tabId === tabId)
      if (idx < 0) return
      this.tabs.splice(idx, 1)
      if (this.activeTabId === tabId) {
        this.activeTabId = this.tabs[this.tabs.length - 1]?.tabId ?? null
      }
    },
  },
})
