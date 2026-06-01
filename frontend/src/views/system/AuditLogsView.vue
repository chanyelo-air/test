<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { auditApi, rbacApi, type AuditLog } from '@/api'

const logs = ref<AuditLog[]>([])
const total = ref(0)
const loading = ref(false)
const users = ref<Array<{ id: number; username: string }>>([])

const filters = ref({
  action: '',
  user_id: null as number | null,
  host_id: null as number | null,
  keyword: '',
  page: 1,
  page_size: 20,
})

const actionOptions = [
  'terminal:connect',
  'terminal:disconnect',
  'terminal:command',
  'terminal:blocked',
  'job:blocked',
  'sftp:upload',
  'sftp:download',
  'sftp:mkdir',
  'sftp:delete',
  'sftp:rename',
  'sftp:write',
]

function formatTime(value?: string) {
  return value?.replace('T', ' ').slice(0, 19) || '-'
}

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
    if (filters.value.action) params.action = filters.value.action
    if (filters.value.user_id) params.user_id = filters.value.user_id
    if (filters.value.host_id) params.host_id = filters.value.host_id
    if (filters.value.keyword) params.keyword = filters.value.keyword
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

function onPageChange(page: number) {
  filters.value.page = page
  load()
}

onMounted(async () => {
  await loadUsers()
  await load()
})
</script>

<template>
  <el-card>
    <p class="page-toolbar-hint" style="margin: 0 0 16px">操作审计记录，支持按动作、用户、主机筛选</p>
    <el-form :inline="true" class="filters" @submit.prevent="search">
      <el-form-item label="动作">
        <el-select v-model="filters.action" clearable placeholder="全部" style="width: 180px">
          <el-option v-for="a in actionOptions" :key="a" :label="a" :value="a" />
        </el-select>
      </el-form-item>
      <el-form-item label="用户">
        <el-select v-model="filters.user_id" clearable placeholder="全部" style="width: 140px">
          <el-option v-for="u in users" :key="u.id" :label="u.username" :value="u.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="主机ID">
        <el-input
          :model-value="filters.host_id ?? ''"
          clearable
          placeholder="主机 ID"
          style="width: 100px"
          @update:model-value="(v: string) => (filters.host_id = v ? Number(v) : null)"
        />
      </el-form-item>
      <el-form-item label="关键词">
        <el-input v-model="filters.keyword" clearable placeholder="动作模糊搜索" style="width: 160px" />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="search">查询</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="logs" stripe>
      <el-table-column prop="id" label="ID" width="70" />
      <el-table-column prop="created_at" label="时间" width="170">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column prop="username" label="用户" width="110" />
      <el-table-column prop="action" label="动作" width="160" />
      <el-table-column label="主机" width="120">
        <template #default="{ row }">{{ row.host_name || row.host_id || '-' }}</template>
      </el-table-column>
      <el-table-column prop="ip_address" label="来源 IP" width="130" />
      <el-table-column label="详情" min-width="200">
        <template #default="{ row }">
          <span class="detail-text">{{ row.detail ? JSON.stringify(row.detail) : '-' }}</span>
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
  </el-card>
</template>

<style scoped>
.filters { margin-bottom: 12px; }
.pager { margin-top: 16px; display: flex; justify-content: flex-end; }
.detail-text { font-size: 12px; color: #606266; word-break: break-all; }
</style>
