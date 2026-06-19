<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Search, Connection, Monitor, ArrowRight, Folder, MoreFilled } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { databaseApi, cmdbApi, type DatabaseInstanceSpec, type DatabaseTreeNodeSpec } from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'
import type { FormRules } from 'element-plus'

const router = useRouter()
const auth = useAuthStore()

const loading = ref(false)
const instances = ref<DatabaseInstanceSpec[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const keyword = ref('')
const dbTypeFilter = ref('')

const treeData = ref<DatabaseTreeNodeSpec[]>([])
const treeRef = ref()
const currentNode = ref<DatabaseTreeNodeSpec | null>(null)
const parentForNewGroup = ref<DatabaseTreeNodeSpec | null>(null)
const groupDialogVisible = ref(false)
const editingGroup = ref<DatabaseTreeNodeSpec | null>(null)
const groupForm = ref({ name: '', description: '' })

const listTitle = computed(() => {
  if (!currentNode.value) return '全部实例'
  if (currentNode.value.node_type === 'instance') return `实例 · ${currentNode.value.name}`
  return `实例列表 · ${currentNode.value.name}`
})

const flatGroups = computed(() => {
  const result: { id: number; label: string }[] = []
  function walk(nodes: DatabaseTreeNodeSpec[], prefix = '') {
    for (const n of nodes) {
      if (n.node_type !== 'group' || n.id <= 0) {
        if (n.children?.length) walk(n.children, prefix)
        continue
      }
      const label = prefix ? `${prefix} / ${n.name}` : n.name
      result.push({ id: n.id, label })
      if (n.children?.length) walk(n.children, label)
    }
  }
  walk(treeData.value)
  return result
})

const moveGroupOptions = computed(() => [
  { id: null as number | null, label: '未分组' },
  ...flatGroups.value,
])

const selectedInstances = ref<DatabaseInstanceSpec[]>([])
const moveDialogVisible = ref(false)
const moveInstanceIds = ref<number[]>([])
const moveTargetGroupId = ref<number | null>(null)
const moving = ref(false)

const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref()
const form = ref({
  name: '',
  db_type: 'mysql',
  host: '',
  port: 3306,
  db_name: '',
  credential_id: null as number | null,
  group_id: null as number | null,
})
const advancedVisible = ref(false)
const useSsl = ref(false)
const pgSchema = ref('')
const sqlChangeRequiresTicket = ref(false)
const connTimeout = ref(10)
const extraPairs = ref<{ key: string; value: string }[]>([])

function addExtraPair() {
  extraPairs.value.push({ key: '', value: '' })
}
function removeExtraPair(idx: number) {
  extraPairs.value.splice(idx, 1)
}

function buildExtraParams(): Record<string, unknown> {
  const params: Record<string, unknown> = {}
  if (useSsl.value) params['use_ssl'] = true
  if (pgSchema.value) params['pg_schema'] = pgSchema.value
  if (sqlChangeRequiresTicket.value) params['sql_change_requires_ticket'] = true
  if (connTimeout.value !== 10) params['connect_timeout'] = connTimeout.value
  for (const pair of extraPairs.value) {
    if (pair.key.trim()) params[pair.key.trim()] = pair.value
  }
  return Object.keys(params).length ? params : {}
}
const formRules: FormRules = {
  name: [{ required: true, message: '请输入名称', trigger: 'blur' }],
  db_type: [{ required: true, message: '请选择数据库类型', trigger: 'change' }],
  host: [{ required: true, message: '请输入主机地址', trigger: 'blur' }],
  port: [{ required: true, message: '请输入端口', trigger: 'blur' }],
}
const probingId = ref<number | null>(null)
const probingResult = ref<Record<number, { is_alive: boolean; error?: string }>>({})
const credentials = ref<{ id: number; name: string; cred_type: string; username: string | null }[]>([])

const canManage = computed(() => auth.hasPermission('database:manage'))
const canQuery = computed(() => auth.hasPermission('database:query') || canManage.value)

const DB_CRED_TYPE_MAP: Record<string, string[]> = {
  mysql: ['mysql', 'database'],
  postgresql: ['postgresql', 'database'],
  redis: ['redis', 'database'],
  mongodb: ['mongodb', 'database'],
}

const CRED_TYPE_LABELS: Record<string, string> = {
  mysql: 'MySQL',
  postgresql: 'PostgreSQL',
  redis: 'Redis',
  mongodb: 'MongoDB',
  database: '数据库（通用）',
}

const dbCredentials = computed(() => {
  const allowed = DB_CRED_TYPE_MAP[form.value.db_type] || []
  return credentials.value.filter(c => allowed.includes(c.cred_type))
})

const DB_TYPES = [
  { value: 'mysql', label: 'MySQL' },
  { value: 'postgresql', label: 'PostgreSQL' },
  { value: 'redis', label: 'Redis' },
  { value: 'mongodb', label: 'MongoDB' },
]

const dbTypeLabels: Record<string, string> = {
  mysql: 'MySQL',
  postgresql: 'PostgreSQL',
  redis: 'Redis',
  mongodb: 'MongoDB',
}

const defaultPorts: Record<string, number> = {
  mysql: 3306,
  postgresql: 5432,
  redis: 6379,
  mongodb: 27017,
}

function formatProbeTime(value: string | null) {
  return value ? formatLocalDateTime(value) : '-'
}

function onDbTypeChange(val: string) {
  if (!editingId.value) {
    form.value.port = defaultPorts[val] || 3306
  }
  if (form.value.credential_id && !dbCredentials.value.some(c => c.id === form.value.credential_id)) {
    form.value.credential_id = null
  }
}

async function fetchData(resetPage = false) {
  if (resetPage) page.value = 1
  loading.value = true
  try {
    const params: {
      page: number
      page_size: number
      keyword?: string
      db_type?: string
      group_id?: number
      instance_id?: number
      ungrouped?: boolean
    } = {
      page: page.value,
      page_size: pageSize.value,
      keyword: keyword.value || undefined,
      db_type: dbTypeFilter.value || undefined,
    }
    if (currentNode.value?.node_type === 'instance') {
      params.instance_id = currentNode.value.id
    } else if (currentNode.value?.node_type === 'group') {
      if (currentNode.value.id === 0) params.ungrouped = true
      else params.group_id = currentNode.value.id
    }
    const { data } = await databaseApi.list(params)
    instances.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

async function loadTree() {
  const { data } = await databaseApi.groupTree()
  treeData.value = data
  if (currentNode.value?.key) {
    await nextTick()
    treeRef.value?.setCurrentKey(currentNode.value.key)
  }
}

function showAllInstances() {
  currentNode.value = null
  treeRef.value?.setCurrentKey(null)
  fetchData(true)
}

function onTreeClick(data: DatabaseTreeNodeSpec) {
  currentNode.value = data
  fetchData(true)
}

function openGroupDialog(group?: DatabaseTreeNodeSpec, asChildOf?: DatabaseTreeNodeSpec) {
  editingGroup.value = group || null
  parentForNewGroup.value = asChildOf || null
  groupForm.value = group
    ? { name: group.name, description: group.description || '' }
    : { name: '', description: '' }
  groupDialogVisible.value = true
}

function currentGroupIdForCreate(): number | null {
  if (currentNode.value?.node_type === 'group' && currentNode.value.id > 0) {
    return currentNode.value.id
  }
  return null
}

async function saveGroup() {
  if (!groupForm.value.name.trim()) {
    ElMessage.warning('请填写分组名称')
    return
  }
  if (editingGroup.value) {
    await databaseApi.updateGroup(editingGroup.value.id, groupForm.value)
    ElMessage.success('分组已更新')
  } else {
    await databaseApi.createGroup({
      name: groupForm.value.name.trim(),
      description: groupForm.value.description || undefined,
      parent_id: parentForNewGroup.value?.id ?? currentGroupIdForCreate() ?? null,
    })
    ElMessage.success('分组已创建')
  }
  groupDialogVisible.value = false
  parentForNewGroup.value = null
  await loadTree()
}

async function deleteGroup(group: DatabaseTreeNodeSpec) {
  if (group.id <= 0) return
  await ElMessageBox.confirm(`确定删除分组「${group.name}」及其子目录？`, '确认', { type: 'warning' })
  await databaseApi.deleteGroup(group.id)
  ElMessage.success('分组已删除')
  if (currentNode.value?.node_type === 'group' && currentNode.value.id === group.id) {
    currentNode.value = null
    treeRef.value?.setCurrentKey(null)
    await fetchData(true)
  }
  await loadTree()
}

function handleSearch() {
  fetchData(true)
}

watch(dbTypeFilter, () => fetchData(true))

async function handleDelete(row: DatabaseInstanceSpec) {
  try {
    await ElMessageBox.confirm(`确定删除数据库实例「${row.name}」？`, '确认删除', { type: 'warning' })
    await databaseApi.delete(row.id)
    ElMessage.success('已删除')
    if (currentNode.value?.node_type === 'instance' && currentNode.value.id === row.id) {
      currentNode.value = null
      treeRef.value?.setCurrentKey(null)
    }
    await loadTree()
    await fetchData()
  } catch {
    // cancelled
  }
}

function openCreate() {
  editingId.value = null
  form.value = {
    name: '',
    db_type: 'mysql',
    host: '',
    port: 3306,
    db_name: '',
    credential_id: null,
    group_id: currentGroupIdForCreate(),
  }
  advancedVisible.value = false
  useSsl.value = false
  pgSchema.value = ''
  sqlChangeRequiresTicket.value = false
  connTimeout.value = 10
  extraPairs.value = []
  dialogVisible.value = true
}

function openEdit(row: DatabaseInstanceSpec) {
  editingId.value = row.id
  form.value = {
    name: row.name,
    db_type: row.db_type,
    host: row.host,
    port: row.port,
    db_name: row.db_name,
    credential_id: row.credential_id,
    group_id: row.group_id,
  }
  // Restore advanced options from extra_params
  const ep = row.extra_params || {}
  useSsl.value = !!ep.use_ssl
  pgSchema.value = (ep.pg_schema as string) || ''
  sqlChangeRequiresTicket.value = !!ep.sql_change_requires_ticket
  connTimeout.value = (ep.connect_timeout as number) || 10
  const known = new Set(['use_ssl', 'pg_schema', 'connect_timeout', 'sql_change_requires_ticket'])
  extraPairs.value = Object.entries(ep)
    .filter(([k]) => !known.has(k))
    .map(([k, v]) => ({ key: k, value: String(v ?? '') }))
  advancedVisible.value = Object.keys(ep).length > 0
  dialogVisible.value = true
}

async function submitForm() {
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  const payload = { ...form.value, extra_params: buildExtraParams() }
  try {
    if (editingId.value) {
      await databaseApi.update(editingId.value, payload)
      ElMessage.success('已更新')
    } else {
      await databaseApi.create(payload)
      ElMessage.success('已创建')
    }
    dialogVisible.value = false
    await loadTree()
    await fetchData()
  } catch {
    // error handled by interceptor
  }
}

async function handleProbe(row: DatabaseInstanceSpec) {
  probingId.value = row.id
  try {
    const { data } = await databaseApi.probe(row.id)
    probingResult.value[row.id] = { is_alive: data.is_alive, error: data.error || undefined }
    if (data.is_alive) {
      ElMessage.success(`连接成功 (${data.duration_ms}ms)`)
    } else {
      ElMessage.error(`连接失败: ${data.error}`)
    }
    row.is_alive = data.is_alive
    row.last_probed_at = new Date().toISOString()
  } finally {
    probingId.value = null
  }
}

function openConsoleFromTree(node: DatabaseTreeNodeSpec) {
  openConsole({ id: node.id, name: node.name, db_type: node.db_type || 'mysql' } as DatabaseInstanceSpec)
}

async function openEditFromTree(node: DatabaseTreeNodeSpec) {
  try {
    const { data } = await databaseApi.get(node.id)
    openEdit(data)
  } catch {
    ElMessage.error('加载实例信息失败')
  }
}

async function deleteInstanceFromTree(node: DatabaseTreeNodeSpec) {
  await handleDelete({ id: node.id, name: node.name } as DatabaseInstanceSpec)
}

function defaultMoveTargetGroupId(): number | null {
  if (currentNode.value?.node_type === 'group' && currentNode.value.id > 0) {
    return currentNode.value.id
  }
  return flatGroups.value[0]?.id ?? null
}

function openMoveDialog(rows?: DatabaseInstanceSpec[] | { id: number }[]) {
  const targets = rows?.length ? rows : selectedInstances.value
  if (!targets.length) {
    ElMessage.warning('请先选择要移动的实例')
    return
  }
  moveInstanceIds.value = targets.map((r) => r.id)
  moveTargetGroupId.value = defaultMoveTargetGroupId()
  moveDialogVisible.value = true
}

function openMoveFromTree(node: DatabaseTreeNodeSpec) {
  openMoveDialog([{ id: node.id }])
}

async function confirmMoveInstances() {
  moving.value = true
  try {
    const { data } = await databaseApi.moveInstances({
      instance_ids: moveInstanceIds.value,
      target_group_id: moveTargetGroupId.value,
    })
    ElMessage.success(data.message || '移动成功')
    moveDialogVisible.value = false
    selectedInstances.value = []
    await loadTree()
    await fetchData()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err.response?.data?.detail || '移动失败')
  } finally {
    moving.value = false
  }
}

function onInstanceSelectionChange(rows: DatabaseInstanceSpec[]) {
  selectedInstances.value = rows
}

function openConsole(row: DatabaseInstanceSpec, inNewWindow = false) {
  const url = `/database/console/${row.id}`
  if (inNewWindow) {
    window.open(`${window.location.origin}${url}`, '_blank', 'noopener')
    return
  }
  router.push({ name: 'database-console', params: { id: row.id } })
}

async function loadCredentials() {
  try {
    const { data } = await cmdbApi.credentialsAll()
    credentials.value = data.items
  } catch {
    credentials.value = []
  }
}

onMounted(() => {
  loadTree()
  fetchData()
  loadCredentials()
})
</script>

<template>
  <el-row :gutter="16" class="database-list-view">
    <el-col :span="8">
      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <span>实例分组</span>
            <el-button v-if="canManage" link type="primary" @click="openGroupDialog()">新建分组</el-button>
          </div>
        </template>
        <div
          class="all-instances-item"
          :class="{ active: !currentNode }"
          @click="showAllInstances"
        >
          全部实例
        </div>
        <el-tree
          ref="treeRef"
          :data="treeData"
          node-key="key"
          :props="{ label: 'name', children: 'children' }"
          highlight-current
          class="group-tree"
          @node-click="onTreeClick"
        >
          <template #default="{ data }">
            <div class="tree-node" :class="{ 'tree-node-instance': data.node_type === 'instance' }">
              <span class="tree-node-name">
                <el-icon v-if="data.node_type === 'group'" class="tree-node-icon"><Folder /></el-icon>
                <el-tag
                  v-if="data.node_type === 'instance' && data.db_type"
                  size="small"
                  :type="data.db_type === 'mysql' ? 'primary' : data.db_type === 'postgresql' ? 'success' : data.db_type === 'redis' ? 'warning' : 'info'"
                  class="tree-type-tag"
                >
                  {{ dbTypeLabels[data.db_type] || data.db_type }}
                </el-tag>
                <span>{{ data.name }}</span>
              </span>
              <span
                v-if="data.node_type === 'group' && data.id > 0 && canManage"
                class="tree-actions"
                @click.stop
              >
                <el-button link type="primary" size="small" @click="openGroupDialog(undefined, data)">子目录</el-button>
                <el-button link type="primary" size="small" @click="openGroupDialog(data)">编辑</el-button>
                <el-button link type="danger" size="small" @click="deleteGroup(data)">删</el-button>
              </span>
              <span
                v-else-if="data.node_type === 'instance' && canManage"
                class="tree-actions"
                @click.stop
              >
                <el-button v-if="canQuery" link type="primary" size="small" @click="openConsoleFromTree(data)">SQL</el-button>
                <el-button link type="primary" size="small" @click="openMoveFromTree(data)">移动</el-button>
                <el-button link type="primary" size="small" @click="openEditFromTree(data)">编辑</el-button>
                <el-button link type="danger" size="small" @click="deleteInstanceFromTree(data)">删</el-button>
              </span>
              <span
                v-else-if="data.node_type === 'instance' && canQuery && !canManage"
                class="tree-actions"
                @click.stop
              >
                <el-button link type="primary" size="small" @click="openConsoleFromTree(data)">SQL</el-button>
              </span>
            </div>
          </template>
        </el-tree>
      </el-card>
    </el-col>

    <el-col :span="16">
      <el-card shadow="never">
        <template #header>
          <div class="card-header">
            <span>{{ listTitle }}</span>
            <div class="header-actions">
              <el-input
                v-model="keyword"
                placeholder="搜索实例名称"
                clearable
                style="width: 200px"
                @keyup.enter="handleSearch"
                @clear="handleSearch"
              >
                <template #prefix>
                  <el-icon><Search /></el-icon>
                </template>
              </el-input>
              <el-select v-model="dbTypeFilter" placeholder="数据库类型" clearable style="width: 130px">
                <el-option v-for="t in DB_TYPES" :key="t.value" :label="t.label" :value="t.value" />
              </el-select>
              <el-button @click="() => fetchData()" :icon="Refresh">刷新</el-button>
              <el-button
                v-if="canManage && selectedInstances.length"
                @click="openMoveDialog()"
              >
                移动到 ({{ selectedInstances.length }})
              </el-button>
              <el-button v-if="canManage" type="primary" :icon="Plus" @click="openCreate">新建实例</el-button>
            </div>
          </div>
        </template>

        <el-table :data="instances" v-loading="loading" stripe @selection-change="onInstanceSelectionChange">
      <el-table-column v-if="canManage" type="selection" width="48" />
      <el-table-column prop="name" label="名称" min-width="120" />
      <el-table-column prop="group_name" label="分组" width="100" show-overflow-tooltip />
      <el-table-column prop="db_type" label="类型" width="120">
        <template #default="{ row }">
          <el-tag :type="row.db_type === 'mysql' ? 'primary' : row.db_type === 'postgresql' ? 'success' : row.db_type === 'redis' ? 'warning' : 'info'">
            {{ dbTypeLabels[row.db_type] || row.db_type }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column prop="host" label="主机" width="160" />
      <el-table-column prop="port" label="端口" width="80" />
      <el-table-column prop="db_name" label="数据库名" width="120" show-overflow-tooltip />
      <el-table-column prop="credential_name" label="凭证" width="100" show-overflow-tooltip />
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="row.is_alive ? 'success' : 'info'" size="small">
            {{ row.is_alive ? '在线' : '未检测' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="最近检测" width="160">
        <template #default="{ row }">
          <span class="probe-time">{{ formatProbeTime(row.last_probed_at) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button size="small" :icon="Connection" @click="handleProbe(row)" :loading="probingId === row.id">
            测试
          </el-button>
          <el-button
            v-if="canQuery"
            size="small"
            type="primary"
            :icon="Monitor"
            @click="openConsole(row)"
            @click.middle.prevent="openConsole(row, true)"
          >
            SQL 窗口
          </el-button>
          <el-dropdown
            v-if="canManage"
            trigger="click"
            @command="(cmd: string) => cmd === 'edit' ? openEdit(row) : cmd === 'move' ? openMoveDialog([row]) : handleDelete(row)"
          >
            <el-button size="small" :icon="MoreFilled" />
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="edit">编辑</el-dropdown-item>
                <el-dropdown-item command="move">移动</el-dropdown-item>
                <el-dropdown-item command="delete" divided>删除</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </template>
      </el-table-column>
    </el-table>

    <div class="pagination-wrap">
      <el-pagination
        v-model:current-page="page"
        v-model:page-size="pageSize"
        :total="total"
        :page-sizes="[10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        @current-change="fetchData"
        @size-change="fetchData"
      />
    </div>
      </el-card>
    </el-col>

    <el-dialog v-model="groupDialogVisible" :title="editingGroup ? '编辑分组' : '新建分组'" width="440px">
      <el-form label-width="80px">
        <el-form-item label="名称" required>
          <el-input v-model="groupForm.name" placeholder="如：生产环境 / dev" />
        </el-form-item>
        <el-form-item label="说明">
          <el-input v-model="groupForm.description" type="textarea" :rows="2" placeholder="可选" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="groupDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveGroup">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="moveDialogVisible" title="移动实例到其他分组" width="480px">
      <p class="move-hint">将移动 {{ moveInstanceIds.length }} 个实例到目标分组（含子分组路径展示）。</p>
      <el-form label-width="90px">
        <el-form-item label="目标分组" required>
          <el-select v-model="moveTargetGroupId" filterable placeholder="选择分组或未分组" style="width: 100%">
            <el-option v-for="g in moveGroupOptions" :key="g.id ?? 'ungrouped'" :label="g.label" :value="g.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="moveDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="moving" @click="confirmMoveInstances">确认移动</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="dialogVisible"
      :title="editingId ? '编辑实例' : '新建实例'"
      width="520px"
      :close-on-click-modal="false"
    >
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="100px">
        <el-form-item label="名称" prop="name">
          <el-input v-model="form.name" placeholder="自定义实例名称" />
        </el-form-item>
        <el-form-item label="数据库类型" prop="db_type">
          <el-select v-model="form.db_type" style="width: 100%" @change="onDbTypeChange">
            <el-option v-for="t in DB_TYPES" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="主机地址" prop="host">
          <el-input v-model="form.host" placeholder="IP 或域名" />
        </el-form-item>
        <el-form-item label="端口" prop="port">
          <el-input-number v-model="form.port" :min="1" :max="65535" style="width: 100%" />
        </el-form-item>
        <el-form-item label="数据库名" prop="db_name">
          <el-input v-model="form.db_name" placeholder="连接时默认的库名（可选）" />
        </el-form-item>
        <el-form-item label="使用凭证">
          <el-select v-model="form.credential_id" placeholder="可选，留空则免密连接" clearable style="width: 100%">
            <el-option
              v-for="cred in dbCredentials"
              :key="cred.id"
              :label="`${cred.name} · ${CRED_TYPE_LABELS[cred.cred_type] || cred.cred_type}${cred.username ? ' (' + cred.username + ')' : ''}`"
              :value="cred.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="所属分组">
          <el-select v-model="form.group_id" placeholder="未分组" clearable style="width: 100%">
            <el-option v-for="g in flatGroups" :key="g.id" :label="g.label" :value="g.id" />
          </el-select>
        </el-form-item>

        <!-- 高级选项 -->
        <el-divider style="margin: 8px 0" />
        <el-button
          text
          size="small"
          @click="advancedVisible = !advancedVisible"
          style="margin-bottom: 8px"
        >
          <el-icon :style="{ transform: advancedVisible ? 'rotate(90deg)' : '' }" style="transition: transform .15s">
            <ArrowRight />
          </el-icon>
          高级选项
        </el-button>
        <template v-if="advancedVisible && form.db_type === 'postgresql'">
          <el-form-item label="Schema">
            <el-input v-model="pgSchema" placeholder="public（默认）" />
          </el-form-item>
        </template>
        <template v-if="advancedVisible">
          <el-form-item
            v-if="form.db_type === 'mysql' || form.db_type === 'postgresql'"
            label="写操作走工单"
          >
            <el-switch v-model="sqlChangeRequiresTicket" />
            <span class="form-hint">开启后即使有 edit 权限也须提交 SQL 工单</span>
          </el-form-item>
          <el-form-item label="SSL 连接">
            <el-switch v-model="useSsl" />
          </el-form-item>
          <el-form-item label="超时(秒)">
            <el-input-number v-model="connTimeout" :min="1" :max="120" style="width: 100%" />
          </el-form-item>
          <el-form-item label="扩展参数">
            <div style="width: 100%">
              <div v-for="(pair, idx) in extraPairs" :key="idx" style="display: flex; gap: 6px; margin-bottom: 4px">
                <el-input v-model="pair.key" placeholder="key" size="small" style="flex: 1" />
                <el-input v-model="pair.value" placeholder="value" size="small" style="flex: 1" />
                <el-button size="small" text @click="removeExtraPair(idx)">✕</el-button>
              </div>
              <el-button size="small" text @click="addExtraPair">+ 添加参数</el-button>
            </div>
          </el-form-item>
        </template>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="submitForm">保存</el-button>
      </template>
    </el-dialog>
  </el-row>
</template>

<style scoped>
.move-hint {
  margin: 0 0 16px;
  font-size: 14px;
  color: var(--el-text-color-regular);
}
.database-list-view {
  padding: 16px;
}
.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.header-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  justify-content: flex-end;
}
.all-instances-item {
  padding: 10px 12px;
  margin-bottom: 8px;
  border-radius: var(--op-radius, 2px);
  cursor: pointer;
  font-size: 14px;
  color: var(--op-text);
  background: var(--el-fill-color-lighter);
  border: 1px solid transparent;
  transition: background 0.15s, border-color 0.15s, color 0.15s;
}
.all-instances-item:hover {
  background: var(--wb-hover);
}
.all-instances-item.active {
  background: var(--wb-hover-strong);
  border-color: rgba(59, 130, 246, 0.35);
  color: var(--wb-accent);
  font-weight: 600;
}
.tree-node {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 4px;
  min-width: 0;
  width: 100%;
  padding-right: 2px;
  color: var(--op-text);
}

.group-tree {
  width: 100%;
  background: transparent;
  --el-tree-node-hover-bg-color: var(--wb-hover);
  color: var(--op-text);
}

.group-tree :deep(.el-tree-node__content) {
  height: auto;
  min-height: 32px;
  padding-top: 2px;
  padding-bottom: 2px;
  width: 100%;
  color: var(--op-text);
}

.group-tree :deep(.el-tree-node__content:hover) {
  background: var(--wb-hover);
}

.group-tree :deep(.el-tree-node.is-current > .el-tree-node__content) {
  background: var(--wb-hover-strong);
}

.group-tree :deep(.el-tree-node__expand-icon) {
  color: var(--op-text-muted);
}

.tree-node-name {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  min-width: 0;
  flex: 1;
  color: var(--op-text);
}

.group-tree :deep(.el-tree-node.is-current > .el-tree-node__content) .tree-node-name {
  color: var(--wb-accent);
  font-weight: 500;
}

.tree-node-icon {
  flex-shrink: 0;
  color: var(--op-text-secondary);
  font-size: 14px;
}

.tree-actions {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 0;
  opacity: 0.85;
  white-space: nowrap;
}

.tree-node:hover .tree-actions {
  opacity: 1;
}

.tree-actions :deep(.el-button) {
  padding: 0 4px;
  margin: 0;
  font-size: 12px;
}
.tree-node-instance .tree-node-name {
  font-size: 13px;
}
.tree-type-tag {
  flex-shrink: 0;
}
.pagination-wrap {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
}
.probe-time {
  font-size: 12px;
  color: var(--op-text-muted);
}
</style>
