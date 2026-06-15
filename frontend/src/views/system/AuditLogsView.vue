<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { auditApi, rbacApi, terminalApi, type AuditLog } from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const logs = ref<AuditLog[]>([])
const total = ref(0)
const loading = ref(false)
const users = ref<Array<{ id: number; username: string }>>([])
const hosts = ref<Array<{ id: number; name: string }>>([])
const actionOptions = ref<Array<{ action: string; label: string }>>([])
const detailVisible = ref(false)
const detailRow = ref<AuditLog | null>(null)

const filters = ref({
  action: '',
  user_id: null as number | null,
  host_id: null as number | null,
  keyword: '',
  timeRange: null as [Date, Date] | null,
  page: 1,
  page_size: 20,
})

const DETAIL_LABELS: Record<string, string> = {
  path: '路径',
  command: '命令',
  host: '主机',
  session_id: '会话 ID',
  rule: '规则',
  line: '行号',
  script_preview: '脚本预览',
  username: '用户名',
  auth_type: '登录方式',
  changes: '变更项',
  keys: '配置项',
  secret_keys: '敏感配置项',
  run_id: '发布单 ID',
  app_id: '应用 ID',
  app_env_id: '环境 ID',
  app_name: '应用',
  env_name: '环境',
  image_tag: '版本',
  build_number: '构建号',
  needs_approval: '需审批',
  host_count: '主机数',
  template_id: '模板 ID',
  name: '名称',
  reason: '原因',
  comment: '备注',
  actor_username: '操作人',
  cred_type: '凭证类型',
  hostname: '主机名',
  host_type: '主机类型',
  node_id: '目录 ID',
  target_node_id: '目标目录',
  target_node_name: '目标目录名',
  host_ids: '主机 ID 列表',
  count: '数量',
  created: '新增数',
  updated: '更新数',
  skipped: '跳过数',
  filename: '文件名',
  bound_hosts: '绑定主机数',
  source_name: '源凭证',
  source_cred_type: '源凭证类型',
  target_project_ids: '目标项目',
  copied_count: '复制数量',
  provider: '仓库类型',
  secret: '密钥',
  git_env_count: 'Git 任务数',
  image_env_count: '镜像任务数',
  grantee_type: '授权对象类型',
  grantee_id: '授权对象 ID',
  grant_count: '授权条数',
  target_type: '目标类型',
  target_label: '授权目标',
  allow_actions: '允许操作',
  target_host_ids: '主机 ID',
  target_app_ids: '应用 ID',
  target_job_ids: '作业模板 ID',
  region: '区域',
  sync_mode: '同步模式',
  is_enabled: '是否启用',
  total_fetched: '拉取数量',
  credential_id: '凭证 ID',
  code: '项目编码',
  role: '成员角色',
  user_id: '用户 ID',
  app_id: '应用 ID',
  app_name: '应用',
  source_name: '源应用',
  deploy_type: '发布方式',
  publish_target: '发布目标',
  pipeline_runs: '关联发布数',
}

function formatTime(value?: string) {
  return formatLocalDateTime(value)
}

function formatDetailValue(value: unknown): string {
  if (value === null || value === undefined) return '-'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (Array.isArray(value)) return value.join(', ')
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function detailSummary(detail?: Record<string, unknown>) {
  if (!detail) return '-'
  const entries = Object.entries(detail).slice(0, 2)
  return entries
    .map(([key, value]) => `${DETAIL_LABELS[key] || key}: ${formatDetailValue(value)}`)
    .join(' · ')
}

function openDetail(row: AuditLog) {
  detailRow.value = row
  detailVisible.value = true
}

const detailEntries = computed(() => {
  if (!detailRow.value?.detail) return []
  return Object.entries(detailRow.value.detail).map(([key, value]) => ({
    key,
    label: DETAIL_LABELS[key] || key,
    value: formatDetailValue(value),
  }))
})

async function loadUsers() {
  const { data } = await rbacApi.users()
  users.value = data.map((u) => ({ id: u.id, username: u.username }))
}

async function loadHosts() {
  try {
    const { data } = await terminalApi.hosts()
    hosts.value = data.map((h) => ({ id: h.id, name: h.name }))
  } catch {
    hosts.value = []
  }
}

async function loadActions() {
  const { data } = await auditApi.actions()
  actionOptions.value = data.items
}

async function load() {
  loading.value = true
  try {
    const params: Record<string, unknown> = {
      page: filters.value.page,
      page_size: filters.value.page_size,
    }
    if (filters.value.action) params.action = filters.value.action
    if (filters.value.user_id) params.user_id = filters.value.user_id
    if (filters.value.host_id) params.host_id = filters.value.host_id
    if (filters.value.keyword) params.keyword = filters.value.keyword
    if (filters.value.timeRange?.[0]) {
      params.start_time = filters.value.timeRange[0].toISOString()
    }
    if (filters.value.timeRange?.[1]) {
      params.end_time = filters.value.timeRange[1].toISOString()
    }
    const { data } = await auditApi.logs(params)
    logs.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function search() {
  filters.value.page = 1
  load()
}

function resetFilters() {
  filters.value.action = ''
  filters.value.user_id = null
  filters.value.host_id = null
  filters.value.keyword = ''
  filters.value.timeRange = null
  search()
}

function onPageChange(page: number) {
  filters.value.page = page
  load()
}

onMounted(async () => {
  await Promise.all([loadUsers(), loadHosts(), loadActions()])
  await load()
})
</script>

<template>
  <el-card>
    <p class="page-toolbar-hint" style="margin: 0 0 16px">
      操作审计记录，覆盖登录、权限、配置、发布、终端与 SFTP 等关键操作
    </p>
    <el-form :inline="true" class="filters" @submit.prevent="search">
      <el-form-item label="时间">
        <el-date-picker
          v-model="filters.timeRange"
          type="datetimerange"
          range-separator="至"
          start-placeholder="开始"
          end-placeholder="结束"
          style="width: 360px"
        />
      </el-form-item>
      <el-form-item label="动作">
        <el-select v-model="filters.action" clearable filterable placeholder="全部" style="width: 200px">
          <el-option
            v-for="item in actionOptions"
            :key="item.action"
            :label="item.label"
            :value="item.action"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="用户">
        <el-select v-model="filters.user_id" clearable filterable placeholder="全部" style="width: 140px">
          <el-option v-for="u in users" :key="u.id" :label="u.username" :value="u.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="主机">
        <el-select v-model="filters.host_id" clearable filterable placeholder="全部" style="width: 160px">
          <el-option v-for="h in hosts" :key="h.id" :label="h.name" :value="h.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="关键词">
        <el-input
          v-model="filters.keyword"
          clearable
          placeholder="动作/用户/主机/详情"
          style="width: 180px"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="logs" stripe>
      <el-table-column prop="id" label="ID" width="70" />
      <el-table-column prop="created_at" label="时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column prop="username" label="用户" width="110" />
      <el-table-column label="动作" width="160">
        <template #default="{ row }">
          <span>{{ row.action_label || row.action }}</span>
        </template>
      </el-table-column>
      <el-table-column label="主机" width="120">
        <template #default="{ row }">{{ row.host_name || row.host_id || '-' }}</template>
      </el-table-column>
      <el-table-column prop="ip_address" label="来源 IP" width="130" />
      <el-table-column label="详情" min-width="220">
        <template #default="{ row }">
          <span class="detail-text">{{ detailSummary(row.detail) }}</span>
          <el-button v-if="row.detail" link type="primary" @click="openDetail(row)">查看</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pager">
      <el-pagination
        background
        layout="total, prev, pager, next"
        :total="total"
        :page-size="filters.page_size"
        :current-page="filters.page"
        @current-change="onPageChange"
      />
    </div>

    <el-drawer v-model="detailVisible" title="审计详情" size="420px">
      <template v-if="detailRow">
        <el-descriptions :column="1" border>
          <el-descriptions-item label="ID">{{ detailRow.id }}</el-descriptions-item>
          <el-descriptions-item label="时间">{{ formatTime(detailRow.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="用户">{{ detailRow.username || detailRow.user_id || '-' }}</el-descriptions-item>
          <el-descriptions-item label="动作">{{ detailRow.action_label || detailRow.action }}</el-descriptions-item>
          <el-descriptions-item label="主机">{{ detailRow.host_name || detailRow.host_id || '-' }}</el-descriptions-item>
          <el-descriptions-item label="来源 IP">{{ detailRow.ip_address || '-' }}</el-descriptions-item>
          <el-descriptions-item v-if="detailRow.resource_type" label="资源类型">
            {{ detailRow.resource_type }}
          </el-descriptions-item>
          <el-descriptions-item v-if="detailRow.resource_id" label="资源 ID">
            {{ detailRow.resource_id }}
          </el-descriptions-item>
        </el-descriptions>
        <div v-if="detailEntries.length" class="detail-block">
          <div class="detail-block-title">扩展信息</div>
          <el-descriptions :column="1" border>
            <el-descriptions-item v-for="item in detailEntries" :key="item.key" :label="item.label">
              <span class="detail-value">{{ item.value }}</span>
            </el-descriptions-item>
          </el-descriptions>
        </div>
      </template>
    </el-drawer>
  </el-card>
</template>

<style scoped>
.filters { margin-bottom: 12px; }
.pager { margin-top: 16px; display: flex; justify-content: flex-end; }
.detail-text { font-size: 12px; color: var(--el-text-color-regular); word-break: break-all; margin-right: 8px; }
.detail-block { margin-top: 16px; }
.detail-block-title { margin-bottom: 8px; font-weight: 600; color: var(--el-text-color-primary); }
.detail-value { word-break: break-all; white-space: pre-wrap; }
</style>
