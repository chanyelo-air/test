<script setup lang="ts">
import { computed, onActivated, onMounted, onUnmounted, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useTerminalStore } from '@/stores/terminal'
import { useBrandingStore } from '@/stores/branding'
import TerminalWatermark from '@/components/TerminalWatermark.vue'
import { TerminalSession, type TerminalHost } from '@/utils/terminal'

const emit = defineEmits<{
  'tab-change': [hostId: number]
  'tab-close': [hostId: number]
}>()

const terminalStore = useTerminalStore()
const branding = useBrandingStore()
const containerMap = new Map<string, HTMLElement>()
const sessions = new Map<string, TerminalSession>()

const watermarkEnabled = computed(() => branding.terminal_watermark_enabled === true)

async function refreshWatermarkConfig() {
  await branding.load()
}

onMounted(() => {
  void refreshWatermarkConfig()
  window.addEventListener('focus', refreshWatermarkConfig)
})

onUnmounted(() => {
  window.removeEventListener('focus', refreshWatermarkConfig)
})

const activeTab = computed({
  get: () => terminalStore.activeTabId ?? '',
  set: (val: string) => {
    if (!val) return
    terminalStore.setActive(val)
    const tab = terminalStore.tabs.find((t) => t.tabId === val)
    if (tab) {
      emit('tab-change', tab.host.id)
      sessions.get(val)?.sendResize()
    }
  },
})

const tabs = computed(() => terminalStore.tabs)

function setContainerRef(el: HTMLElement | null, tabId: string) {
  if (el) containerMap.set(tabId, el)
}

function openHost(host: TerminalHost) {
  if (!host.has_credential) {
    ElMessage.warning('该主机未绑定 SSH 凭证，请先绑定')
    return
  }
  const tabId = terminalStore.openHost(host)
  activateSession(tabId)
}

function activateSession(tabId: string) {
  setTimeout(() => {
    ensureSession(tabId)
    sessions.get(tabId)?.sendResize()
  }, 50)
}

function ensureSession(tabId: string) {
  if (sessions.has(tabId)) return
  const el = containerMap.get(tabId)
  const tab = terminalStore.tabs.find((t) => t.tabId === tabId)
  if (!el || !tab) return
  const session = new TerminalSession(tab.host, el)
  sessions.set(tabId, session)
  session.connect()
}

function switchTo(tabId: string) {
  terminalStore.setActive(tabId)
  activateSession(tabId)
}

function closeTab(tabId: string) {
  const tab = terminalStore.tabs.find((t) => t.tabId === tabId)
  const hostId = tab?.host.id
  const session = sessions.get(tabId)
  session?.dispose()
  sessions.delete(tabId)
  containerMap.delete(tabId)
  terminalStore.closeTab(tabId)
  if (hostId) emit('tab-close', hostId)
}

function disposeAll() {
  sessions.forEach((s) => s.dispose())
  sessions.clear()
  containerMap.clear()
}

function resetAll() {
  disposeAll()
  terminalStore.$patch({ tabs: [], activeTabId: null })
}

function resizeActive() {
  if (terminalStore.activeTabId) {
    sessions.get(terminalStore.activeTabId)?.sendResize()
  }
}

watch(
  () => terminalStore.tabs.map((t) => t.tabId).join(','),
  () => {
    terminalStore.tabs.forEach((t) => setTimeout(() => ensureSession(t.tabId), 50))
  },
)

watch(
  () => terminalStore.activeTabId,
  (tabId) => {
    if (tabId) {
      setTimeout(() => {
        ensureSession(tabId)
        sessions.get(tabId)?.sendResize()
      }, 50)
    }
  },
)

onActivated(resizeActive)
onUnmounted(disposeAll)

defineExpose({ openHost, switchTo, closeTab, disposeAll, resetAll, resizeActive })
</script>

<template>
  <div class="terminal-panel">
    <el-tabs
      v-if="tabs.length"
      v-model="activeTab"
      type="card"
      closable
      class="terminal-tabs"
      @tab-remove="closeTab"
    >
      <el-tab-pane
        v-for="tab in tabs"
        :key="tab.tabId"
        :label="tab.label"
        :name="tab.tabId"
        class="terminal-pane"
      >
        <div class="xterm-wrap">
          <div
            :ref="(el) => setContainerRef(el as HTMLElement, tab.tabId)"
            class="xterm-container"
            @click="() => { sessions.get(tab.tabId)?.focus(); sessions.get(tab.tabId)?.sendResize() }"
          />
          <TerminalWatermark v-if="watermarkEnabled" />
        </div>
      </el-tab-pane>
    </el-tabs>
    <div v-else class="terminal-empty">
      <el-empty description="请在左侧资产树中选择主机连接" />
    </div>
  </div>
</template>

<style scoped>
.terminal-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: #1e1e1e;
  overflow: hidden;
}

.terminal-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.terminal-tabs :deep(.el-tabs__header) {
  margin: 0;
  background: #2d2d2d;
  border-bottom: 1px solid #404040;
}

.terminal-tabs :deep(.el-tabs__item) {
  color: #ccc;
  border-color: #404040 !important;
}

.terminal-tabs :deep(.el-tabs__item.is-active) {
  color: #fff;
  background: #1e1e1e;
}

.terminal-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
}

.terminal-tabs :deep(.el-tab-pane) {
  height: 100%;
}

.terminal-pane {
  height: 100%;
  display: flex;
  flex-direction: column;
}

.xterm-wrap {
  position: relative;
  flex: 1;
  min-height: 0;
  width: 100%;
  isolation: isolate;
}

.xterm-container {
  height: 100%;
  min-height: 0;
  width: 100%;
  background: #1e1e1e;
  padding: 4px;
}

.terminal-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #1e1e1e;
}

.terminal-empty :deep(.el-empty__description) {
  color: #999;
}
</style>
