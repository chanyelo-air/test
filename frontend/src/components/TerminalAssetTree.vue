<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Folder, Monitor, Refresh, Search } from '@element-plus/icons-vue'
import { cmdbApi, terminalApi } from '@/api'
import type { TerminalHost } from '@/utils/terminal'

const props = defineProps<{
  connectedIds: number[]
  activeHostId: number | null
}>()

const emit = defineEmits<{
  connect: [host: TerminalHost]
}>()

interface TreeNode {
  id: string
  label: string
  type: 'node' | 'host'
  host?: TerminalHost
  children?: TreeNode[]
}

const loading = ref(false)
const keyword = ref('')
const treeRef = ref()
const treeData = ref<TreeNode[]>([])
const hostMap = ref<Map<number, TerminalHost>>(new Map())

function toTerminalHost(h: TerminalHost): TerminalHost {
  return {
    id: h.id,
    node_id: h.node_id,
    name: h.name,
    hostname: h.hostname,
    port: h.port,
    host_type: h.host_type,
    jump_host_name: h.jump_host_name,
    has_credential: h.has_credential,
  }
}

function attachHosts(nodes: any[], hostsByNode: Map<number, TerminalHost[]>): TreeNode[] {
  const result: TreeNode[] = []
  for (const node of nodes) {
    const childNodes = attachHosts(node.children || [], hostsByNode)
    const childHosts = (hostsByNode.get(node.id) || []).map((h) => ({
      id: `host-${h.id}`,
      label: h.name,
      type: 'host' as const,
      host: h,
    }))
    const children = [...childNodes, ...childHosts]
    if (children.length) {
      result.push({
        id: `node-${node.id}`,
        label: node.name,
        type: 'node',
        children,
      })
    }
  }
  return result
}

async function loadTree() {
  loading.value = true
  try {
    const [{ data: nodes }, { data: hosts }] = await Promise.all([cmdbApi.tree(), terminalApi.hosts()])
    const connectable = hosts
      .filter((h: TerminalHost) => h.has_credential)
      .map((h: TerminalHost) => toTerminalHost(h))
    hostMap.value = new Map(connectable.map((h) => [h.id, h]))

    const hostsByNode = new Map<number, TerminalHost[]>()
    const orphans: TerminalHost[] = []
    for (const h of connectable) {
      const nodeId = h.node_id
      if (nodeId) {
        const list = hostsByNode.get(nodeId) || []
        list.push(h)
        hostsByNode.set(nodeId, list)
      } else {
        orphans.push(h)
      }
    }

    const tree = attachHosts(nodes, hostsByNode)
    if (orphans.length) {
      tree.push({
        id: 'node-orphan',
        label: '未分组',
        type: 'node',
        children: orphans.map((h) => ({
          id: `host-${h.id}`,
          label: h.name,
          type: 'host' as const,
          host: h,
        })),
      })
    }
    treeData.value = tree
  } catch (err: any) {
    ElMessage.error(err?.response?.data?.detail || '加载资产树失败')
  } finally {
    loading.value = false
  }
}

function filterTree(nodes: TreeNode[], kw: string): TreeNode[] {
  if (!kw) return nodes
  const result: TreeNode[] = []
  for (const node of nodes) {
    if (node.type === 'host') {
      const h = node.host!
      const text = `${h.name} ${h.hostname} ${h.port}`.toLowerCase()
      if (text.includes(kw)) result.push(node)
      continue
    }
    const children = filterTree(node.children || [], kw)
    if (children.length || node.label.toLowerCase().includes(kw)) {
      result.push({ ...node, children: children.length ? children : node.children })
    }
  }
  return result
}

const displayTree = computed(() => filterTree(treeData.value, keyword.value.trim().toLowerCase()))

function onNodeClick(data: TreeNode) {
  if (data.type !== 'host' || !data.host) return
  emit('connect', data.host)
}

function isConnected(data: TreeNode) {
  return data.type === 'host' && data.host ? props.connectedIds.includes(data.host.id) : false
}

function isActive(data: TreeNode) {
  return data.type === 'host' && data.host ? props.activeHostId === data.host.id : false
}

watch(
  () => props.activeHostId,
  (id) => {
    if (id) treeRef.value?.setCurrentKey?.(`host-${id}`)
  },
)

onMounted(loadTree)

defineExpose({ reload: loadTree, getHost: (id: number) => hostMap.value.get(id) })
</script>

<template>
  <div class="asset-tree">
    <div class="asset-tree-header">
      <span class="asset-tree-title">我的资产</span>
      <el-button :icon="Refresh" link :loading="loading" @click="loadTree" />
    </div>
    <div class="asset-tree-search">
      <el-input v-model="keyword" :prefix-icon="Search" placeholder="搜索主机" clearable />
    </div>
    <el-scrollbar v-loading="loading" class="asset-tree-scroll">
      <el-tree
        ref="treeRef"
        :data="displayTree"
        node-key="id"
        default-expand-all
        highlight-current
        :expand-on-click-node="false"
        @node-click="onNodeClick"
      >
        <template #default="{ data }">
          <span class="tree-node" :class="{ connected: isConnected(data), active: isActive(data) }">
            <el-icon class="tree-icon">
              <Folder v-if="data.type === 'node'" />
              <Monitor v-else />
            </el-icon>
            <span class="tree-label">{{ data.label }}</span>
            <span v-if="data.type === 'host' && data.host" class="tree-addr">
              {{ data.host.hostname }}
            </span>
            <span v-if="isConnected(data)" class="conn-dot" title="已连接" />
          </span>
        </template>
      </el-tree>
      <el-empty v-if="!loading && !displayTree.length" description="暂无可连接主机" :image-size="64" />
    </el-scrollbar>
  </div>
</template>

<style scoped>
.asset-tree {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: #fff;
  border-right: 1px solid #e4e7ed;
}

.asset-tree-header {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 8px;
}

.asset-tree-title {
  font-size: 14px;
  font-weight: 600;
  color: #303133;
}

.asset-tree-search {
  flex-shrink: 0;
  padding: 0 12px 10px;
}

.asset-tree-scroll {
  flex: 1;
  min-height: 0;
  padding: 0 8px 12px;
}

.tree-node {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  flex: 1;
  padding-right: 8px;
  font-size: 13px;
}

.tree-node.connected .tree-label {
  color: #059669;
  font-weight: 500;
}

.tree-node.active .tree-label {
  color: #2563eb;
  font-weight: 600;
}

.tree-icon {
  flex-shrink: 0;
  color: #909399;
}

.tree-label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tree-addr {
  flex-shrink: 0;
  font-size: 11px;
  color: #a8abb2;
  font-family: Consolas, monospace;
}

.conn-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #22c55e;
  flex-shrink: 0;
  margin-left: auto;
}

.asset-tree :deep(.el-tree-node__content) {
  height: 32px;
  border-radius: 6px;
}

.asset-tree :deep(.el-tree-node.is-current > .el-tree-node__content) {
  background: #ecf5ff;
}
</style>
