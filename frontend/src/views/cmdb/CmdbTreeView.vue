<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cmdbApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { openTerminalWindow } from '@/utils/openTerminalWindow'
import type { TerminalHost } from '@/utils/terminal'

const auth = useAuthStore()
const router = useRouter()
const canManage = computed(() => auth.hasPermission('cmdb:manage'))
const canAccessHost = computed(() => auth.hasPermission('terminal:connect'))

const treeData = ref<any[]>([])
const treeRef = ref()
const hosts = ref<any[]>([])
const credentials = ref<any[]>([])
const jumpHosts = ref<any[]>([])
const currentNode = ref<any>(null)
const parentForNewNode = ref<any>(null)
const hostKeyword = ref('')

const nodeDialogVisible = ref(false)
const editingNode = ref<any>(null)
const nodeForm = ref({ name: '', description: '' })

const hostDialogVisible = ref(false)
const editingHost = ref<any>(null)
interface DockerEnvItem { key: string; value: string }
interface DockerVolumeItem { source: string; target: string }

const hostForm = ref({
  name: '',
  hostname: '',
  port: 22,
  host_type: 'direct',
  node_id: 0,
  credential_id: null as number | null,
  jump_host_id: null as number | null,
  inner_ip: '',
  outer_ip: '',
  meta_json: '{}',
  docker_network: '',
  docker_env: [] as DockerEnvItem[],
  docker_volumes: [] as DockerVolumeItem[],
  docker_ports: [] as string[],
  docker_args: '',
})

const bindDialogVisible = ref(false)
const bindTarget = ref<any>(null)
const bindCredId = ref<number | null>(null)

const moveDialogVisible = ref(false)
const moveTargetNodeId = ref<number | null>(null)
const moveHostIds = ref<number[]>([])
const moving = ref(false)
const selectedHosts = ref<any[]>([])

const importInput = ref<HTMLInputElement | null>(null)
const importLoading = ref(false)
const probeLoading = ref(false)

const cloudRegions = ref<{ aliyun: string[]; tencent: string[] }>({ aliyun: [], tencent: [] })
const syncDialogVisible = ref(false)
const syncProvider = ref<'aliyun' | 'tencent'>('aliyun')
const syncLoading = ref(false)
const syncForm = ref({
  node_id: null as number | null,
  credential_id: null as number | null,
  region: '',
})

const sshCredentials = computed(() =>
  credentials.value.filter((c) => c.cred_type === 'ssh_key' || c.cred_type === 'ssh_password'),
)
const cloudCredentials = computed(() =>
  credentials.value.filter(
    (c) => c.cred_type === 'cloud_aksk' && (!c.description || c.description === syncProvider.value),
  ),
)

const regionOptions = computed(() =>
  syncProvider.value === 'aliyun' ? cloudRegions.value.aliyun : cloudRegions.value.tencent,
)

const SOURCE_LABELS: Record<string, string> = {
  aliyun: '阿里云',
  tencent: '腾讯云',
  excel: 'Excel',
  manual: '手动',
}

const HOST_TYPE_MAP: Record<string, { label: string; type: string }> = {
  direct: { label: '外网直连', type: 'success' },
  jump: { label: '跳板机', type: 'warning' },
  internal: { label: '内网机', type: 'info' },
}

const filteredHosts = computed(() => {
  const kw = hostKeyword.value.trim().toLowerCase()
  if (!kw) return hosts.value
  return hosts.value.filter(
    (h) =>
      h.name?.toLowerCase().includes(kw) ||
      h.hostname?.toLowerCase().includes(kw) ||
      h.credential_name?.toLowerCase().includes(kw) ||
      h.node_name?.toLowerCase().includes(kw),
  )
})

const hostListTitle = computed(() =>
  currentNode.value ? `主机列表 · ${currentNode.value.name}` : '全部主机',
)

const flatNodes = computed(() => {
  const result: { id: number; label: string }[] = []
  function walk(nodes: any[], prefix = '') {
    for (const n of nodes) {
      const label = prefix ? `${prefix} / ${n.name}` : n.name
      result.push({ id: n.id, label })
      if (n.children?.length) walk(n.children, label)
    }
  }
  walk(treeData.value)
  return result
})

const newNodeParentName = computed(() => {
  if (parentForNewNode.value) return parentForNewNode.value.name
  if (currentNode.value) return currentNode.value.name
  return '根级分组'
})

const hostStats = computed(() => ({
  total: hosts.value.length,
  bound: hosts.value.filter((h) => h.credential_id).length,
  unbound: hosts.value.filter((h) => !h.credential_id).length,
  online: hosts.value.filter((h) => h.is_alive && h.last_probed_at).length,
  offline: hosts.value.filter((h) => !h.is_alive && h.last_probed_at).length,
  unknown: hosts.value.filter((h) => !h.last_probed_at).length,
}))

function hostProbeLabel(row: any) {
  if (!row.last_probed_at) return { text: '未探测', type: 'info' as const }
  return row.is_alive
    ? { text: '在线', type: 'success' as const }
    : { text: '离线', type: 'danger' as const }
}

async function probeHosts(hostIds?: number[]) {
  probeLoading.value = true
  try {
    const { data } = await cmdbApi.probeHosts(hostIds?.length ? { host_ids: hostIds } : undefined)
    ElMessage.success(`探活完成：在线 ${data.online}，离线 ${data.offline}`)
    if (currentNode.value) await loadHosts(currentNode.value.id)
    else await loadAllHosts()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '探活失败')
  } finally {
    probeLoading.value = false
  }
}

async function probeSingleHost(row: any) {
  probeLoading.value = true
  try {
    await cmdbApi.probeHost(row.id)
    ElMessage.success(`主机 ${row.name} 探活完成`)
    if (currentNode.value) await loadHosts(currentNode.value.id)
    else await loadAllHosts()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '探活失败')
  } finally {
    probeLoading.value = false
  }
}

async function loadTree() {
  const { data } = await cmdbApi.tree()
  treeData.value = data
}

async function loadCredentials() {
  const { data } = await cmdbApi.credentials()
  credentials.value = data
}

async function loadJumpHosts() {
  const { data } = await cmdbApi.allHosts()
  jumpHosts.value = data.filter((h: any) => h.host_type === 'jump' || h.host_type === 'direct')
}

async function loadAllHosts() {
  const { data } = await cmdbApi.allHosts()
  hosts.value = data
}

async function refreshHosts() {
  if (currentNode.value) {
    const { data } = await cmdbApi.hosts(currentNode.value.id)
    hosts.value = data
  } else {
    await loadAllHosts()
  }
}

async function onNodeClick(node: any) {
  currentNode.value = node
  const { data } = await cmdbApi.hosts(node.id)
  hosts.value = data
}

async function showAllHosts() {
  currentNode.value = null
  treeRef.value?.setCurrentKey(null)
  await loadAllHosts()
}

function openNodeDialog(node?: any, asChildOf?: any) {
  editingNode.value = node || null
  parentForNewNode.value = asChildOf || null
  nodeForm.value = node
    ? { name: node.name, description: node.description || '' }
    : { name: '', description: '' }
  nodeDialogVisible.value = true
}

async function saveNode() {
  if (!nodeForm.value.name.trim()) {
    ElMessage.warning('请填写节点名称')
    return
  }
  if (editingNode.value) {
    await cmdbApi.updateNode(editingNode.value.id, nodeForm.value)
    ElMessage.success('分组已更新')
  } else {
    await cmdbApi.createNode({
      name: nodeForm.value.name,
      description: nodeForm.value.description,
      parent_id: parentForNewNode.value?.id ?? currentNode.value?.id ?? null,
    })
    ElMessage.success('分组已创建')
  }
  nodeDialogVisible.value = false
  parentForNewNode.value = null
  await loadTree()
}

async function deleteNode(node: any) {
  await ElMessageBox.confirm(`确定删除分组「${node.name}」及其子目录？`, '确认', { type: 'warning' })
  await cmdbApi.deleteNode(node.id)
  ElMessage.success('分组已删除')
  if (currentNode.value?.id === node.id) {
    currentNode.value = null
    await loadAllHosts()
  }
  await loadTree()
}

function openHostDialog(host?: any) {
  if (!host && !currentNode.value && !flatNodes.value.length) {
    ElMessage.warning('请先创建资产分组')
    return
  }
  editingHost.value = host || null
  const meta = host?.meta || {}
  const dc = meta.docker || {}
  hostForm.value = host
    ? {
        name: host.name,
        hostname: host.hostname,
        port: host.port,
        host_type: host.host_type,
        node_id: host.node_id,
        credential_id: host.credential_id,
        jump_host_id: host.jump_host_id,
        inner_ip: host.inner_ip || '',
        outer_ip: host.outer_ip || '',
        meta_json: JSON.stringify(meta, null, 2),
        docker_network: dc.network || '',
        docker_env: Object.entries(dc.env || {}).map(([k, v]) => ({ key: k, value: String(v) })),
        docker_volumes: (dc.volumes || []).map((v: any) => typeof v === 'string' ? { source: v.split(':')[0], target: v.split(':')[1] || '' } : { source: v.source || '', target: v.target || '' }),
        docker_ports: Array.isArray(dc.ports) ? [...dc.ports] : [],
        docker_args: dc.args || '',
      }
    : {
        name: '',
        hostname: '',
        port: 22,
        host_type: 'direct',
        node_id: currentNode.value?.id ?? flatNodes.value[0]?.id ?? 0,
        credential_id: credentials.value[0]?.id || null,
        jump_host_id: null,
        inner_ip: '',
        outer_ip: '',
        meta_json: '{}',
        docker_network: '',
        docker_env: [] as { key: string; value: string }[],
        docker_volumes: [] as { source: string; target: string }[],
        docker_ports: [] as string[],
        docker_args: '',
      }
  hostDialogVisible.value = true
}

async function saveHost() {
  if (!hostForm.value.name.trim() || !hostForm.value.hostname.trim()) {
    ElMessage.warning('请填写主机名称和 IP')
    return
  }
  if (!hostForm.value.credential_id) {
    ElMessage.warning('请选择 SSH 凭证')
    return
  }
  if (hostForm.value.host_type === 'internal' && !hostForm.value.jump_host_id) {
    ElMessage.warning('内网主机必须选择跳板机')
    return
  }
  let meta: any = null
  if (hostForm.value.meta_json && hostForm.value.meta_json.trim()) {
    try {
      meta = JSON.parse(hostForm.value.meta_json)
    } catch {
      ElMessage.warning('主机扩展参数（JSON）格式不正确')
      return
    }
  }
  if (!meta) meta = {}
  const docker: any = {}
  if (hostForm.value.docker_network) docker.network = hostForm.value.docker_network
  const env: Record<string, string> = {}
  for (const e of hostForm.value.docker_env) {
    if (e.key.trim()) env[e.key.trim()] = e.value
  }
  if (Object.keys(env).length) docker.env = env
  const vols: string[] = []
  for (const v of hostForm.value.docker_volumes) {
    if (v.source.trim() && v.target.trim()) vols.push(`${v.source}:${v.target}`)
  }
  if (vols.length) docker.volumes = vols
  if (hostForm.value.docker_ports.length) docker.ports = [...hostForm.value.docker_ports]
  if (hostForm.value.docker_args) docker.args = hostForm.value.docker_args
  if (Object.keys(docker).length) meta.docker = docker
  else delete meta.docker
  hostForm.value.meta_json = JSON.stringify(meta, null, 2)

  const { meta_json, docker_network, docker_env, docker_volumes, docker_ports, docker_args, ...rest } = hostForm.value
  const payload = {
    ...rest,
    inner_ip: hostForm.value.inner_ip || null,
    outer_ip: hostForm.value.outer_ip || null,
    meta,
  }
  if (editingHost.value) {
    await cmdbApi.updateHost(editingHost.value.id, payload)
    ElMessage.success('主机已更新')
  } else {
    await cmdbApi.createHost(payload)
    ElMessage.success('主机已创建')
  }
  hostDialogVisible.value = false
  await loadJumpHosts()
  await refreshHosts()
}

async function deleteHost(row: any) {
  await ElMessageBox.confirm(`确定删除主机「${row.name}」？`, '确认', { type: 'warning' })
  await cmdbApi.deleteHost(row.id)
  ElMessage.success('主机已删除')
  await loadJumpHosts()
  await refreshHosts()
}

function openMoveDialog(rows?: any[]) {
  const targets = rows?.length ? rows : selectedHosts.value
  if (!targets.length) {
    ElMessage.warning('请先选择要移动的主机')
    return
  }
  if (!flatNodes.value.length) {
    ElMessage.warning('请先创建资产分组')
    return
  }
  moveHostIds.value = targets.map((h) => h.id)
  moveTargetNodeId.value = currentNode.value?.id ?? flatNodes.value[0]?.id ?? null
  moveDialogVisible.value = true
}

async function confirmMoveHosts() {
  if (!moveTargetNodeId.value) {
    ElMessage.warning('请选择目标目录')
    return
  }
  moving.value = true
  try {
    const { data } = await cmdbApi.moveHosts({
      host_ids: moveHostIds.value,
      target_node_id: moveTargetNodeId.value,
    })
    ElMessage.success(data.message || '移动成功')
    moveDialogVisible.value = false
    selectedHosts.value = []
    await refreshHosts()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '移动失败')
  } finally {
    moving.value = false
  }
}

function onHostSelectionChange(rows: any[]) {
  selectedHosts.value = rows
}

async function bindCredential(row: any) {
  if (!credentials.value.length) {
    ElMessage.warning('请先在密钥中心添加 SSH 凭证')
    return
  }
  bindTarget.value = row
  bindCredId.value = row.credential_id || credentials.value[0].id
  bindDialogVisible.value = true
}

async function confirmBind() {
  if (!bindTarget.value || !bindCredId.value) return
  await cmdbApi.updateHost(bindTarget.value.id, { credential_id: bindCredId.value })
  ElMessage.success('凭证已绑定')
  bindDialogVisible.value = false
  await refreshHosts()
}

function toTerminalHost(row: any): TerminalHost {
  return {
    id: row.id,
    name: row.name,
    hostname: row.hostname,
    port: row.port,
    host_type: row.host_type,
    has_credential: !!row.credential_id,
  }
}

function ensureHostAccess(row: any): TerminalHost | null {
  if (!canAccessHost.value) {
    ElMessage.warning('无 SSH/SFTP 功能权限')
    return null
  }
  if (!row.credential_id) {
    ElMessage.warning('请先绑定 SSH 凭证')
    return null
  }
  return toTerminalHost(row)
}

function openTerminal(row: any) {
  const host = ensureHostAccess(row)
  if (!host) return
  openTerminalWindow({ hostId: host.id })
}

function openSftp(row: any) {
  const host = ensureHostAccess(row)
  if (!host) return
  openTerminalWindow({ hostId: host.id, tab: 'sftp' })
}

function triggerImport() {
  if (!currentNode.value) {
    ElMessage.warning('请先选择资产分组')
    return
  }
  importInput.value?.click()
}

async function onImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || !currentNode.value) return
  importLoading.value = true
  try {
    const { data } = await cmdbApi.importHosts(currentNode.value.id, file)
    const errHint = data.errors.length ? `，${data.errors.length} 条失败` : ''
    ElMessage.success(`导入完成：新增 ${data.created}，更新 ${data.updated}，跳过 ${data.skipped}${errHint}`)
    if (data.errors.length) {
      ElMessageBox.alert(data.errors.slice(0, 10).join('\n'), '导入详情', { type: 'warning' })
    }
    await refreshHosts()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '导入失败')
  } finally {
    importLoading.value = false
  }
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

async function loadCloudRegions() {
  try {
    const { data } = await cmdbApi.cloudRegions()
    cloudRegions.value = data
  } catch {
    cloudRegions.value = { aliyun: [], tencent: [] }
  }
}

function openSyncDialog() {
  if (!flatNodes.value.length) {
    ElMessage.warning('请先在左侧创建资产分组')
    return
  }
  syncProvider.value = 'aliyun'
  syncForm.value = {
    node_id: currentNode.value?.id ?? flatNodes.value[0]?.id ?? null,
    credential_id: cloudCredentials.value[0]?.id ?? null,
    region: regionOptions.value[0] || '',
  }
  syncDialogVisible.value = true
}

function onSyncProviderChange() {
  syncForm.value.credential_id = cloudCredentials.value[0]?.id ?? null
  syncForm.value.region = regionOptions.value[0] || ''
}

async function submitCloudSync() {
  const { node_id, credential_id, region } = syncForm.value
  if (!node_id) {
    ElMessage.warning('请选择同步到的资产分组')
    return
  }
  if (!credential_id) {
    ElMessage.warning('请先在密钥中心添加对应云厂商的云 AK/SK 凭证')
    return
  }
  if (!region) {
    ElMessage.warning('请选择区域')
    return
  }
  syncLoading.value = true
  try {
    const payload = { credential_id, region, node_id }
    const { data } =
      syncProvider.value === 'aliyun'
        ? await cmdbApi.syncAliyun(payload)
        : await cmdbApi.syncTencent(payload)
    const errHint = data.errors.length ? `，${data.errors.length} 条失败` : ''
    ElMessage.success(
      `同步完成：拉取 ${data.total_fetched}，新增 ${data.created}，更新 ${data.updated}${errHint}`,
    )
    if (data.errors.length) {
      ElMessageBox.alert(data.errors.slice(0, 10).join('\n'), '同步详情', { type: 'warning' })
    }
    syncDialogVisible.value = false
    await refreshHosts()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '同步失败')
  } finally {
    syncLoading.value = false
  }
}

function goSyncRulesSettings() {
  router.push({ path: '/system/settings', query: { tab: 'cmdb' } })
}

async function downloadTemplate() {
  try {
    const blob = await cmdbApi.downloadImportTemplate()
    downloadBlob(blob, 'cmdb_import_template.xlsx')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '下载模板失败')
  }
}

onMounted(async () => {
  await Promise.all([loadTree(), loadCredentials(), loadJumpHosts(), loadAllHosts(), loadCloudRegions()])
})
</script>

<template>
  <el-row :gutter="16">
    <el-col :span="7">
      <el-card>
        <template #header>
          <div class="card-header">
            <span>资产分组</span>
            <el-button v-if="canManage" link type="primary" @click="openNodeDialog()">新建分组</el-button>
          </div>
        </template>
        <div
          class="all-hosts-item"
          :class="{ active: !currentNode }"
          @click="showAllHosts"
        >
          全部主机
        </div>
        <el-tree
          ref="treeRef"
          :data="treeData"
          node-key="id"
          :props="{ label: 'name', children: 'children' }"
          highlight-current
          default-expand-all
          @node-click="onNodeClick"
        >
          <template #default="{ data }">
            <div class="tree-node">
              <span class="tree-node-name">{{ data.name }}</span>
              <span v-if="canManage" class="tree-actions" @click.stop>
                <el-button link type="primary" size="small" @click="openNodeDialog(undefined, data)">子目录</el-button>
                <el-button link type="primary" size="small" @click="openNodeDialog(data)">编辑</el-button>
                <el-button link type="danger" size="small" @click="deleteNode(data)">删</el-button>
              </span>
            </div>
          </template>
        </el-tree>
      </el-card>
    </el-col>

    <el-col :span="17">
      <el-card>
        <template #header>
          <div class="card-header">
            <span>{{ hostListTitle }}</span>
            <div class="header-actions">
              <el-button size="small" :loading="probeLoading" @click="probeHosts()">探活</el-button>
              <template v-if="canManage">
                <el-button size="small" @click="openSyncDialog">手动同步</el-button>
                <el-button link type="primary" size="small" @click="goSyncRulesSettings">同步规则</el-button>
                <el-button v-if="currentNode" size="small" :loading="importLoading" @click="triggerImport">导入 Excel</el-button>
                <el-button link type="primary" size="small" @click="downloadTemplate">下载模板</el-button>
                <el-button type="primary" size="small" @click="openHostDialog()">添加主机</el-button>
              </template>
            </div>
          </div>
        </template>

        <el-row :gutter="12" class="stats-row">
          <el-col :span="4">
            <div class="mini-stat mini-stat--primary">
              <span class="mini-stat-label">主机总数</span>
              <span class="mini-stat-value">{{ hostStats.total }}</span>
            </div>
          </el-col>
          <el-col :span="4">
            <div class="mini-stat mini-stat--success">
              <span class="mini-stat-label">在线</span>
              <span class="mini-stat-value">{{ hostStats.online }}</span>
            </div>
          </el-col>
          <el-col :span="4">
            <div class="mini-stat mini-stat--danger">
              <span class="mini-stat-label">离线</span>
              <span class="mini-stat-value">{{ hostStats.offline }}</span>
            </div>
          </el-col>
          <el-col :span="4">
            <div class="mini-stat mini-stat--info">
              <span class="mini-stat-label">未探测</span>
              <span class="mini-stat-value">{{ hostStats.unknown }}</span>
            </div>
          </el-col>
          <el-col :span="4">
            <div class="mini-stat mini-stat--success">
              <span class="mini-stat-label">已绑凭证</span>
              <span class="mini-stat-value">{{ hostStats.bound }}</span>
            </div>
          </el-col>
          <el-col :span="4">
            <div class="mini-stat mini-stat--warn">
              <span class="mini-stat-label">未绑凭证</span>
              <span class="mini-stat-value">{{ hostStats.unbound }}</span>
            </div>
          </el-col>
        </el-row>

        <div class="toolbar">
          <el-input v-model="hostKeyword" clearable placeholder="搜索名称/IP/凭证/分组" style="width: 260px" />
          <el-button
            v-if="canManage && selectedHosts.length"
            type="primary"
            plain
            @click="openMoveDialog()"
          >
            移动到 ({{ selectedHosts.length }})
          </el-button>
        </div>

        <el-table :data="filteredHosts" stripe @selection-change="onHostSelectionChange">
          <el-table-column v-if="canManage" type="selection" width="42" />
          <el-table-column v-if="!currentNode" prop="node_name" label="所属分组" width="120" />
          <el-table-column prop="name" label="名称" width="110" />
          <el-table-column label="地址" min-width="150">
            <template #default="{ row }">{{ row.hostname }}:{{ row.port }}</template>
          </el-table-column>
          <el-table-column label="类型" width="100">
            <template #default="{ row }">
              <el-tag :type="HOST_TYPE_MAP[row.host_type]?.type || 'info'" size="small">
                {{ HOST_TYPE_MAP[row.host_type]?.label || row.host_type }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="连通性" width="90">
            <template #default="{ row }">
              <el-tag :type="hostProbeLabel(row).type" size="small">{{ hostProbeLabel(row).text }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="credential_name" label="凭证" width="100">
            <template #default="{ row }">
              <el-tag v-if="row.credential_id" type="success" size="small">{{ row.credential_name || '已绑定' }}</el-tag>
              <el-tag v-else type="danger" size="small">未绑定</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="jump_host_name" label="跳板机" width="100">
            <template #default="{ row }">{{ row.jump_host_name || '-' }}</template>
          </el-table-column>
          <el-table-column label="来源" width="90">
            <template #default="{ row }">
              {{ SOURCE_LABELS[row.meta?.source || 'manual'] || row.meta?.source || '手动' }}
            </template>
          </el-table-column>
          <el-table-column label="操作" width="360" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" :loading="probeLoading" @click="probeSingleHost(row)">探活</el-button>
              <el-button
                v-if="canAccessHost"
                link
                type="success"
                :disabled="!row.credential_id"
                @click="openTerminal(row)"
              >
                SSH
              </el-button>
              <el-button
                v-if="canAccessHost"
                link
                type="warning"
                :disabled="!row.credential_id"
                @click="openSftp(row)"
              >
                SFTP
              </el-button>
              <el-button v-if="canManage" link type="primary" @click="openHostDialog(row)">编辑</el-button>
              <el-button v-if="canManage" link type="primary" @click="openMoveDialog([row])">移动</el-button>
              <el-button link type="primary" @click="bindCredential(row)">绑凭证</el-button>
              <el-button v-if="canManage" link type="danger" @click="deleteHost(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-card>
    </el-col>
  </el-row>

  <input ref="importInput" type="file" accept=".xlsx,.xls" style="display: none" @change="onImportFile" />

  <el-dialog
    v-model="nodeDialogVisible"
    :title="editingNode ? '编辑分组' : parentForNewNode ? '新建子目录' : '新建分组'"
    width="420px"
    @closed="parentForNewNode = null"
  >
    <el-form label-width="80px">
      <el-form-item v-if="!editingNode" label="上级分组">
        <el-input :model-value="newNodeParentName" disabled />
      </el-form-item>
      <el-form-item label="名称" required><el-input v-model="nodeForm.name" placeholder="分组名称" /></el-form-item>
      <el-form-item label="描述"><el-input v-model="nodeForm.description" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="nodeDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveNode">保存</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="hostDialogVisible" :title="editingHost ? '编辑主机' : '添加主机'" width="720px">
    <el-form label-width="90px">
      <el-form-item label="所属目录" required>
        <el-select v-model="hostForm.node_id" filterable style="width: 100%">
          <el-option v-for="n in flatNodes" :key="n.id" :label="n.label" :value="n.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="名称" required><el-input v-model="hostForm.name" /></el-form-item>
      <el-form-item label="主机名/IP" required>
        <el-input v-model="hostForm.hostname" placeholder="192.168.1.10" />
        <div class="form-hint">主机名/IP、内网 IP、外网 IP 在全局不可重复</div>
      </el-form-item>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="端口"><el-input-number v-model="hostForm.port" :min="1" :max="65535" style="width: 100%" /></el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="类型">
            <el-select v-model="hostForm.host_type" style="width: 100%">
              <el-option label="外网直连" value="direct" />
              <el-option label="跳板机" value="jump" />
              <el-option label="内网机" value="internal" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item label="SSH 凭证" required>
        <el-select v-model="hostForm.credential_id" placeholder="必选" style="width: 100%">
          <el-option v-for="c in sshCredentials" :key="c.id" :label="c.name" :value="c.id" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="hostForm.host_type === 'internal'" label="跳板机" required>
        <el-select v-model="hostForm.jump_host_id" placeholder="选择跳板机" style="width: 100%">
          <el-option v-for="j in jumpHosts" :key="j.id" :label="`${j.name} (${j.hostname})`" :value="j.id" />
        </el-select>
      </el-form-item>
      <el-row :gutter="12">
        <el-col :span="12"><el-form-item label="内网 IP"><el-input v-model="hostForm.inner_ip" /></el-form-item></el-col>
        <el-col :span="12"><el-form-item label="外网 IP"><el-input v-model="hostForm.outer_ip" /></el-form-item></el-col>
      </el-row>
      <el-divider content-position="left">Docker 发布配置</el-divider>
      <el-form-item label="网络模式">
        <el-select v-model="hostForm.docker_network" clearable placeholder="继承任务环境配置" style="width: 100%">
          <el-option label="bridge（默认）" value="bridge" />
          <el-option label="host" value="host" />
          <el-option label="none" value="none" />
        </el-select>
        <div class="form-hint">与任务环境配置冲突时，此配置优先</div>
      </el-form-item>
      <el-form-item label="环境变量">
        <div style="width: 100%">
          <div v-for="(item, i) in hostForm.docker_env" :key="i" style="display: flex; gap: 8px; margin-bottom: 4px">
            <el-input v-model="item.key" placeholder="KEY" style="flex: 1" size="small" />
            <el-input v-model="item.value" placeholder="value" style="flex: 2" size="small" />
            <el-button size="small" @click="hostForm.docker_env.splice(i, 1)">×</el-button>
          </div>
          <el-button size="small" @click="hostForm.docker_env.push({ key: '', value: '' })">+ 添加</el-button>
        </div>
      </el-form-item>
      <el-form-item label="数据卷">
        <div style="width: 100%">
          <div v-for="(item, i) in hostForm.docker_volumes" :key="i" style="display: flex; gap: 8px; margin-bottom: 4px">
            <el-input v-model="item.source" placeholder="/host/path" style="flex: 1" size="small" />
            <el-input v-model="item.target" placeholder="/container/path" style="flex: 1" size="small" />
            <el-button size="small" @click="hostForm.docker_volumes.splice(i, 1)">×</el-button>
          </div>
          <el-button size="small" @click="hostForm.docker_volumes.push({ source: '', target: '' })">+ 添加</el-button>
        </div>
      </el-form-item>
      <el-form-item label="端口映射">
        <div style="width: 100%">
          <div v-for="(_item, i) in hostForm.docker_ports" :key="i" style="display: flex; gap: 8px; margin-bottom: 4px">
            <el-input v-model="hostForm.docker_ports[i]" placeholder="8080:80" style="flex: 1" size="small" />
            <el-button size="small" @click="hostForm.docker_ports.splice(i, 1)">×</el-button>
          </div>
          <el-button size="small" @click="hostForm.docker_ports.push('')">+ 添加</el-button>
        </div>
      </el-form-item>
      <el-form-item label="其他参数">
        <el-input v-model="hostForm.docker_args" placeholder="--restart unless-stopped --memory 4g" />
        <div class="form-hint">追加到 docker run 的额外参数，会覆盖而非继承任务环境配置的同项</div>
      </el-form-item>
      <el-form-item label="原始 JSON">
        <el-input v-model="hostForm.meta_json" type="textarea" :rows="3" />
        <div class="form-hint">所有元数据 JSON，保存时自动与上方 Docker 配置合并</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="hostDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveHost">保存</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="bindDialogVisible" title="绑定 SSH 凭证" width="400px">
    <el-select v-model="bindCredId" placeholder="选择凭证" style="width: 100%">
      <el-option v-for="c in sshCredentials" :key="c.id" :label="c.name" :value="c.id" />
    </el-select>
    <template #footer>
      <el-button @click="bindDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="confirmBind">确定</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="moveDialogVisible" title="移动主机到其他目录" width="480px">
    <p class="move-hint">将移动 {{ moveHostIds.length }} 台主机到目标目录（含子目录展示路径）。</p>
    <el-form label-width="90px">
      <el-form-item label="目标目录" required>
        <el-select v-model="moveTargetNodeId" filterable placeholder="选择目录或子目录" style="width: 100%">
          <el-option v-for="n in flatNodes" :key="n.id" :label="n.label" :value="n.id" />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="moveDialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="moving" @click="confirmMoveHosts">确认移动</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="syncDialogVisible" title="手动同步云主机" width="520px" @closed="syncLoading = false">
    <p class="sync-hint">
      一次性从阿里云/腾讯云拉取 ECS/CVM 到指定分组。定时自动同步请在
      <el-button link type="primary" @click="goSyncRulesSettings">系统设置 → CMDB 云同步</el-button>
      中配置规则。
    </p>
    <el-form label-width="100px">
      <el-form-item label="云厂商" required>
        <el-radio-group v-model="syncProvider" @change="onSyncProviderChange">
          <el-radio value="aliyun">阿里云</el-radio>
          <el-radio value="tencent">腾讯云</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="目标分组" required>
        <el-select v-model="syncForm.node_id" filterable placeholder="同步到哪个目录" style="width: 100%">
          <el-option v-for="n in flatNodes" :key="n.id" :label="n.label" :value="n.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="云凭证" required>
        <el-select v-model="syncForm.credential_id" filterable placeholder="云 AK/SK" style="width: 100%">
          <el-option v-for="c in cloudCredentials" :key="c.id" :label="c.name" :value="c.id" />
        </el-select>
        <div v-if="!cloudCredentials.length" class="form-hint">请先在密钥中心添加「云 AK/SK」凭证</div>
      </el-form-item>
      <el-form-item label="区域" required>
        <el-select v-model="syncForm.region" filterable placeholder="选择区域" style="width: 100%">
          <el-option v-for="r in regionOptions" :key="r" :label="r" :value="r" />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="syncDialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="syncLoading" @click="submitCloudSync">开始同步</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.card-header { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.header-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.form-hint { font-size: 12px; color: var(--op-text-muted); margin-top: 6px; }
.all-hosts-item {
  padding: 10px 12px;
  margin-bottom: 8px;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
  color: var(--op-text-secondary);
  cursor: pointer;
  border: 1px solid transparent;
}
.all-hosts-item:hover { background: var(--el-fill-color-light); }
.all-hosts-item.active {
  background: var(--el-color-primary-light-9);
  color: var(--op-primary);
  border-color: #bfdbfe;
  font-weight: 600;
}
.tree-node { flex: 1; display: flex; align-items: center; justify-content: space-between; padding-right: 4px; min-width: 0; }
.tree-node-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tree-actions { opacity: 0.6; }
.tree-node:hover .tree-actions { opacity: 1; }
.stats-row { margin-bottom: 16px; }
.toolbar { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.move-hint { margin: 0 0 16px; font-size: 14px; color: var(--el-text-color-regular); }
.sync-hint { margin: 0 0 16px; font-size: 13px; color: var(--op-text-secondary); line-height: 1.6; }
.mini-stat {
  background: var(--el-fill-color-light);
  border: 1px solid var(--op-border);
  border-radius: 8px;
  padding: 12px 16px;
}
.mini-stat--success { background: var(--el-color-success-light-5); border-color: var(--el-color-success-light-7); }
.mini-stat--danger { background: var(--el-color-danger-light-5); border-color: var(--el-color-danger-light-7); }
.mini-stat--warn { background: var(--el-color-warning-light-5); border-color: var(--el-color-warning-light-7); }
.mini-stat--primary { background: var(--el-color-primary-light-5); border-color: var(--el-color-primary-light-7); }
.mini-stat--info { background: var(--el-color-info-light-5); border-color: var(--el-color-info-light-7); }
.mini-stat-label { display: block; font-size: 12px; color: var(--op-text-secondary); }
.mini-stat-value { display: block; font-size: 22px; font-weight: 700; margin-top: 4px; color: var(--op-text); }
</style>
