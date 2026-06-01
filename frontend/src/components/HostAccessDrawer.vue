<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Close, FullScreen, CopyDocument } from '@element-plus/icons-vue'
import WebTerminalPanel from '@/components/WebTerminalPanel.vue'
import SftpPanel from '@/components/SftpPanel.vue'
import type { TerminalHost } from '@/utils/terminal'

const visible = ref(false)
const fullscreen = ref(false)
const activeTab = ref('terminal')
const currentHost = ref<TerminalHost | null>(null)
const terminalPanel = ref<InstanceType<typeof WebTerminalPanel> | null>(null)

const drawerSize = computed(() => (fullscreen.value ? '100%' : '94%'))

const hostTypeLabel: Record<string, string> = {
  direct: '外网直连',
  jump: '跳板机',
  internal: '内网机',
}

function open(host: TerminalHost, tab: 'terminal' | 'sftp' = 'terminal') {
  currentHost.value = host
  activeTab.value = tab
  fullscreen.value = false
  visible.value = true
  if (tab === 'terminal') {
    nextTick(() => terminalPanel.value?.openHost(host))
  }
}

function close() {
  visible.value = false
}

function toggleFullscreen() {
  fullscreen.value = !fullscreen.value
  setTimeout(() => terminalPanel.value?.resizeActive(), 200)
}

function onClosed() {
  terminalPanel.value?.disposeAll()
  currentHost.value = null
  fullscreen.value = false
}

watch(activeTab, (tab) => {
  if (tab === 'terminal' && currentHost.value) {
    nextTick(() => terminalPanel.value?.openHost(currentHost.value!))
  }
})

watch(fullscreen, () => {
  setTimeout(() => terminalPanel.value?.resizeActive(), 200)
})

defineExpose({ open })
</script>

<template>
  <el-drawer
    v-model="visible"
    :size="drawerSize"
    direction="rtl"
    :with-header="false"
    :modal-class="fullscreen ? 'host-access-modal fullscreen' : 'host-access-modal'"
    class="host-access-drawer"
    destroy-on-close
    append-to-body
    @closed="onClosed"
  >
    <div v-if="currentHost" class="access-shell">
      <header class="access-header">
        <div class="access-title">
          <span class="host-name">{{ currentHost.name }}</span>
          <span class="host-addr">{{ currentHost.hostname }}:{{ currentHost.port }}</span>
          <el-tag size="small" type="info">{{ hostTypeLabel[currentHost.host_type] || currentHost.host_type }}</el-tag>
        </div>
        <div class="access-actions">
          <el-button :icon="fullscreen ? CopyDocument : FullScreen" circle @click="toggleFullscreen" />
          <el-button :icon="Close" circle @click="close" />
        </div>
      </header>

      <el-tabs v-model="activeTab" class="access-tabs">
        <el-tab-pane label="SSH 终端" name="terminal">
          <WebTerminalPanel ref="terminalPanel" class="panel-fill" />
        </el-tab-pane>
        <el-tab-pane label="SFTP 文件" name="sftp" lazy>
          <SftpPanel :host-id="currentHost.id" :host-name="currentHost.name" class="panel-fill" />
        </el-tab-pane>
      </el-tabs>
    </div>
  </el-drawer>
</template>

<style scoped>
.access-shell {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--op-bg);
  overflow: hidden;
}

.access-header {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 20px;
  background: var(--op-sidebar-bg);
  color: #fff;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.access-title {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.host-name {
  font-size: 16px;
  font-weight: 600;
}

.host-addr {
  font-size: 13px;
  color: rgba(255, 255, 255, 0.75);
  font-family: Consolas, monospace;
}

.access-actions {
  display: flex;
  gap: 8px;
}

.access-tabs {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  padding: 0 12px 12px;
}

.access-tabs :deep(.el-tabs__header) {
  margin-bottom: 8px;
  background: #fff;
  padding: 0 12px;
  border-radius: 6px;
}

.access-tabs :deep(.el-tabs__content) {
  flex: 1;
  min-height: 0;
}

.access-tabs :deep(.el-tab-pane) {
  height: 100%;
}

.panel-fill {
  height: 100%;
  min-height: 0;
}
</style>

<style>
.host-access-drawer .el-drawer__body {
  padding: 0;
  height: 100%;
  overflow: hidden;
}

.host-access-modal .el-overlay {
  background-color: rgba(0, 0, 0, 0.45);
}

.host-access-modal.fullscreen .el-drawer {
  border-radius: 0;
}
</style>
