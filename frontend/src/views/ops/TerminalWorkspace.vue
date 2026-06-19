<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { DArrowLeft, DArrowRight } from '@element-plus/icons-vue'
import WebTerminalPanel from '@/components/WebTerminalPanel.vue'
import SftpPanel from '@/components/SftpPanel.vue'
import TerminalAssetTree from '@/components/TerminalAssetTree.vue'
import { terminalApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useTerminalStore } from '@/stores/terminal'
import type { TerminalHost } from '@/utils/terminal'
import {
  consumeTerminalPendingConnect,
  type TerminalPendingConnect,
} from '@/utils/openTerminalWindow'

const route = useRoute()
const router = useRouter()
const branding = useBrandingStore()
const auth = useAuthStore()
const terminalStore = useTerminalStore()

const terminalPanel = ref<InstanceType<typeof WebTerminalPanel> | null>(null)
const assetTree = ref<InstanceType<typeof TerminalAssetTree> | null>(null)
const sidebarVisible = ref(true)
const modeTab = ref<'terminal' | 'sftp'>('terminal')

const connectedIds = computed(() => terminalStore.connectedHostIds)
const activeHostId = computed(() => terminalStore.activeHostId)
const activeHost = computed(() => terminalStore.activeHost)
const sftpHosts = computed(() => terminalStore.uniqueHosts)
const sftpActiveTab = computed({
  get: () => (activeHostId.value != null ? String(activeHostId.value) : ''),
  set: (val: string) => {
    const hostId = Number(val)
    if (hostId) {
      terminalStore.focusHost(hostId)
      updateQuery()
    }
  },
})

const hostTypeLabel: Record<string, string> = {
  direct: '外网直连',
  jump: '跳板机',
  internal: '内网机',
}

function buildTerminalQuery(): Record<string, string> {
  const query: Record<string, string> = {}
  if (modeTab.value === 'sftp') query.tab = 'sftp'
  return query
}

function updateQuery() {
  router.replace({ path: '/terminal', query: buildTerminalQuery() })
}

function resolvePendingConnect(): TerminalPendingConnect | null {
  const fromSession = consumeTerminalPendingConnect()
  if (fromSession) return fromSession

  const hostRaw = route.query.host_id
  const hostId = Number(Array.isArray(hostRaw) ? hostRaw[0] : hostRaw)
  if (!Number.isFinite(hostId) || hostId <= 0) return null

  const tabRaw = route.query.tab
  const tab = (Array.isArray(tabRaw) ? tabRaw[0] : tabRaw) === 'sftp' ? 'sftp' : 'terminal'
  return { hostId, tab }
}

function connectHost(host: TerminalHost, tab: 'terminal' | 'sftp' = 'terminal') {
  if (!host.has_credential) {
    ElMessage.warning('该主机未绑定 SSH 凭证')
    return
  }
  modeTab.value = tab
  if (tab === 'terminal') {
    terminalPanel.value?.openHost(host, { forceNew: true })
  } else {
    terminalStore.openHost(host)
  }
  updateQuery()
}

async function resolveHost(hostId: number): Promise<TerminalHost | undefined> {
  const cached = terminalStore.tabs.find((t) => t.host.id === hostId)?.host
  if (cached) return cached
  await nextTick()
  const fromTree = assetTree.value?.getHost(hostId)
  if (fromTree) return fromTree
  const { data } = await terminalApi.hosts()
  return data.find((h: TerminalHost) => h.id === hostId)
}

async function openPendingConnect(): Promise<boolean> {
  const pending = resolvePendingConnect()
  if (!pending) return false

  await assetTree.value?.whenReady()

  const host = await resolveHost(pending.hostId)
  if (!host) {
    ElMessage.warning('主机不存在或无权连接')
    updateQuery()
    return true
  }

  assetTree.value?.revealHost(pending.hostId)
  connectHost(host, pending.tab ?? 'terminal')
  return true
}

function initModeTabFromRoute() {
  const tabRaw = route.query.tab
  if ((Array.isArray(tabRaw) ? tabRaw[0] : tabRaw) === 'sftp') {
    modeTab.value = 'sftp'
  }
}

function restoreSessions() {
  if (!terminalStore.tabs.length || !terminalStore.activeTabId) return
  if (terminalStore.activeHostId) {
    assetTree.value?.revealHost(terminalStore.activeHostId)
  }
  nextTick(() => terminalPanel.value?.switchTo(terminalStore.activeTabId!))
}

function onTabChange(tabId: string) {
  terminalStore.setActive(tabId)
  updateQuery()
}

function onTabClose(_tabId: string) {
  if (!terminalStore.tabs.length) {
    router.replace({ path: '/terminal' })
  } else {
    updateQuery()
  }
}

watch(modeTab, () => {
  if (modeTab.value === 'terminal' && activeHost.value) {
    const tab =
      terminalStore.tabs.find((t) => t.tabId === terminalStore.activeTabId) ??
      terminalStore.tabs.find((t) => t.host.id === activeHost.value!.id)
    nextTick(() => {
      if (tab) {
        terminalPanel.value?.switchTo(tab.tabId)
      } else {
        terminalPanel.value?.openHost(activeHost.value!)
      }
    })
  }
  updateQuery()
})

onMounted(async () => {
  await branding.load()
  if (auth.isLoggedIn && !auth.user) {
    await auth.fetchProfile()
  }
  branding.applyDocumentTitle('Web 终端')
  initModeTabFromRoute()
  await nextTick()
  await assetTree.value?.whenReady()
  if (!(await openPendingConnect())) {
    restoreSessions()
  }
})
</script>

<template>
  <div class="luna-page">
    <aside v-show="sidebarVisible" class="asset-sidebar">
      <TerminalAssetTree
        ref="assetTree"
        :connected-ids="connectedIds"
        :active-host-id="activeHostId"
        @connect="(h) => connectHost(h, 'terminal')"
      />
    </aside>

    <div class="luna-main">
      <button
        type="button"
        class="sidebar-toggle"
        :title="sidebarVisible ? '收起资产树' : '展开资产树'"
        @click="sidebarVisible = !sidebarVisible"
      >
        <el-icon><DArrowLeft v-if="sidebarVisible" /><DArrowRight v-else /></el-icon>
      </button>

      <div class="session-shell">
        <header v-if="activeHost" class="session-header">
          <div class="session-title">
            <span class="host-name">{{ activeHost.name }}</span>
            <span class="host-addr">{{ activeHost.hostname }}:{{ activeHost.port }}</span>
            <el-tag size="small" type="info">
              {{ hostTypeLabel[activeHost.host_type] || activeHost.host_type }}
            </el-tag>
          </div>
        </header>

        <el-tabs v-model="modeTab" class="mode-tabs">
          <el-tab-pane label="SSH 终端" name="terminal">
            <WebTerminalPanel
              ref="terminalPanel"
              class="panel-fill"
              @tab-change="onTabChange"
              @tab-close="onTabClose"
            />
          </el-tab-pane>
          <el-tab-pane label="SFTP 文件" name="sftp" lazy>
            <div v-if="sftpHosts.length" class="sftp-shell">
              <el-tabs
                v-if="sftpHosts.length > 1"
                v-model="sftpActiveTab"
                type="card"
                class="sftp-host-tabs"
              >
                <el-tab-pane
                  v-for="host in sftpHosts"
                  :key="host.id"
                  :label="host.name"
                  :name="String(host.id)"
                >
                  <SftpPanel :host-id="host.id" :host-name="host.name" class="panel-fill" />
                </el-tab-pane>
              </el-tabs>
              <SftpPanel
                v-else-if="activeHost"
                :host-id="activeHost.id"
                :host-name="activeHost.name"
                class="panel-fill"
              />
            </div>
            <el-empty v-else class="panel-empty" description="请从左侧资产树选择主机，或在 CMDB 点击 SFTP" />
          </el-tab-pane>
        </el-tabs>
      </div>
    </div>
  </div>
</template>

<style scoped>
.luna-page {
  height: 100vh;
  display: flex;
  background: var(--op-bg);
  overflow: hidden;
}

.asset-sidebar {
  width: 280px;
  flex-shrink: 0;
  min-height: 0;
  height: 100%;
}

.luna-main {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  position: relative;
}

.sidebar-toggle {
  position: absolute;
  left: 0;
  top: 50%;
  transform: translateY(-50%);
  z-index: 3;
  width: 14px;
  height: 48px;
  border: 1px solid var(--op-border);
  border-left: none;
  border-radius: 0 6px 6px 0;
  background: var(--op-surface-solid);
  color: var(--op-text-secondary);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0;
}

.sidebar-toggle:hover {
  color: var(--op-primary);
  border-color: var(--op-primary);
}

.session-shell {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--op-surface-solid);
  margin: 8px 8px 8px 0;
  border-radius: var(--op-radius-lg);
  overflow: hidden;
  border: 1px solid var(--op-border);
  box-shadow: var(--op-shadow);
}

.session-header {
  flex-shrink: 0;
  padding: 10px 16px;
  border-bottom: 1px solid var(--op-border);
  background: var(--op-surface-muted);
}

.session-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.host-name {
  font-size: 15px;
  font-weight: 600;
  color: var(--op-text);
}

.host-addr {
  font-size: 12px;
  color: var(--op-text-muted);
  font-family: Consolas, monospace;
}

.mode-tabs {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 0 12px 12px;
}

.mode-tabs :deep(.el-tabs__header) {
  margin-bottom: 8px;
}

.mode-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
}

.mode-tabs :deep(.el-tab-pane) {
  height: 100%;
}

.panel-fill {
  height: 100%;
  min-height: 0;
}

.sftp-shell {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.sftp-host-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.sftp-host-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
}

.sftp-host-tabs :deep(.el-tab-pane) {
  height: 100%;
}

.panel-empty {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>

<style>
html,
body,
#app {
  height: 100%;
  margin: 0;
}
</style>
