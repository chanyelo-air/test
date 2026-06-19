<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { auditApi, rbacApi, type AuditLog } from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const route = useRoute()

const logs = ref<AuditLog[]>([])
const total = ref(0)
const loading = ref(false)
const users = ref<Array<{ id: number; username: string }>>([])
const detailVisible = ref(false)
const detailRow = ref<AuditLog | null>(null)

const filters = ref({
  user_id: null as number | null,
  keyword: '',
  sql_ticket_id: null as number | null,
  timeRange: null as [Date, Date] | null,
  page: 1,
  page_size: 20,
})

const DETAIL_LABELS: Record<string, string> = {
  sql_preview: 'SQL 语句',
  query_type: '查询类型',
  action: '操作类型',
  table: '表名',
  column: '列名',
  index: '索引名',
  query_id: '查询 ID',
  sql_ticket_id: 'SQL 工单 ID',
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

function sqlPreview(row: AuditLog): string {
  const preview = row.detail?.sql_preview
  if (typeof preview === 'string' && preview.trim()) return preview
  return '—'
}

function detailSummary(row: AuditLog) {
  const preview = sqlPreview(row)
  if (preview === '—') return detailAction(row)
  const short = preview.replace(/\s+/g, ' ').slice(0, 80)
  return short.length < preview.length ? `${short}…` : short
}

function detailAction(row: AuditLog) {
  const action = row.detail?.action
  if (typeof action === 'string') return action
  const qtype = row.detail?.query_type
  return typeof qtype === 'string' ? qtype : 'SQL 执行'
}

function openDetail(row: AuditLog) {
  detailRow.value = row
  detailVisible.value = true
}

const detailEntries = computed(() => {
  if (!detailRow.value?.detail) return []
  const order = ['sql_preview', 'query_type', 'action', 'table', 'column', 'index']
  const entries = Object.entries(detailRow.value.detail).map(([key, value]) => ({
    key,
    label: DETAIL_LABELS[key] || key,
    value: formatDetailValue(value),
    isSql: key === 'sql_preview',
  }))
  entries.sort((a, b) => {
    const ai = order.indexOf(a.key)
    const bi = order.indexOf(b.key)
    return (ai === -1 ? 99 : ai) - (bi === -1 ? 99 : bi)
  })
  return entries
})

async function loadUsers() {
  const { data } = await rbacApi.users()
  users.value = data.map((u) => ({ id: u.id, username: u.username }))
}

async function load() {
  loading.value = true
  try {
    const params: Record<string, unknown> = {
      page: filters.value.page,
      page_size: filters.value.page_size,
    }
    if (filters.value.sql_ticket_id) {
      params.sql_ticket_id = filters.value.sql_ticket_id
      params.action_prefix = 'sql_ticket'
    } else {
      params.action = 'database:query'
    }
    if (filters.value.user_id) params.user_id = filters.value.user_id
    if (filters.value.keyword) params.keyword = filters.value.keyword
    if (filters.value.timeRange?.[0]) params.start_time = filters.value.timeRange[0].toISOString()
    if (filters.value.timeRange?.[1]) params.end_time = filters.value.timeRange[1].toISOString()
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
  filters.value.user_id = null
  filters.value.keyword = ''
  filters.value.sql_ticket_id = null
  filters.value.timeRange = null
  search()
}

function onPageChange(page: number) {
  filters.value.page = page
  load()
}

onMounted(async () => {
  await loadUsers()
  if (route.query.ticket_id) {
    filters.value.sql_ticket_id = Number(route.query.ticket_id)
  }
  await load()
})
</script>

<template>
  <el-card shadow="never">
    <p class="page-toolbar-hint" style="margin: 0 0 16px">
      记录 SQL 控制台中的查询、DDL、事务及表数据变更操作，便于安全审计与追溯。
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
      <el-form-item label="用户">
        <el-select v-model="filters.user_id" clearable filterable placeholder="全部" style="width: 160px">
          <el-option v-for="u in users" :key="u.id" :label="u.username" :value="u.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="关键词">
        <el-input v-model="filters.keyword" clearable placeholder="SQL / 表名" style="width: 200px" />
      </el-form-item>
      <el-form-item label="工单 ID">
        <el-input-number v-model="filters.sql_ticket_id" :min="1" controls-position="right" placeholder="全部" />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="logs" stripe empty-text="暂无 SQL 审计记录">
      <el-table-column label="时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column prop="username" label="用户" width="120" />
      <el-table-column label="操作" width="120">
        <template #default="{ row }">{{ detailAction(row) }}</template>
      </el-table-column>
      <el-table-column label="SQL / 详情" min-width="320" show-overflow-tooltip>
        <template #default="{ row }">
          <code class="sql-preview">{{ detailSummary(row) }}</code>
        </template>
      </el-table-column>
      <el-table-column label="IP" width="130" prop="ip_address" />
      <el-table-column label="详情" width="80" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openDetail(row)">查看</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pagination">
      <el-pagination
        layout="total, prev, pager, next"
        :total="total"
        :page-size="filters.page_size"
        :current-page="filters.page"
        @current-change="onPageChange"
      />
    </div>
  </el-card>

  <el-dialog v-model="detailVisible" title="SQL 审计详情" width="720px" destroy-on-close>
    <template v-if="detailRow">
      <el-descriptions :column="1" border size="small" class="detail-desc">
        <el-descriptions-item label="时间">{{ formatTime(detailRow.created_at) }}</el-descriptions-item>
        <el-descriptions-item label="用户">{{ detailRow.username || '—' }}</el-descriptions-item>
        <el-descriptions-item label="IP">{{ detailRow.ip_address || '—' }}</el-descriptions-item>
        <el-descriptions-item label="动作">{{ detailRow.action_label || detailRow.action }}</el-descriptions-item>
      </el-descriptions>
      <div v-for="item in detailEntries" :key="item.key" class="detail-block">
        <div class="detail-label">{{ item.label }}</div>
        <pre v-if="item.isSql" class="sql-block">{{ item.value }}</pre>
        <div v-else class="detail-value">{{ item.value }}</div>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.filters { margin-bottom: 12px; }
.pagination { margin-top: 16px; display: flex; justify-content: flex-end; }
.sql-preview { font-family: Consolas, 'JetBrains Mono', monospace; font-size: 12px; color: #303133; }
.detail-desc { margin-bottom: 16px; }
.detail-block { margin-bottom: 12px; }
.detail-label { font-size: 12px; color: var(--op-text-muted); margin-bottom: 4px; }
.detail-value { font-size: 13px; word-break: break-all; }
.sql-block {
  margin: 0; padding: 12px;
  font-size: 12px; line-height: 1.5; max-height: 320px; overflow: auto; white-space: pre-wrap;
}
</style>
