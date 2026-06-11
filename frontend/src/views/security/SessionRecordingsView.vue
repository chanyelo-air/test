<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { securityApi, rbacApi, type TerminalSessionRecord } from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'
import TerminalCastPlayer from '@/components/TerminalCastPlayer.vue'

const records = ref<TerminalSessionRecord[]>([])
const total = ref(0)
const loading = ref(false)
const users = ref<Array<{ id: number; username: string }>>([])

const filters = ref({
  user_id: null as number | null,
  host_id: null as number | null,
  status: '',
  page: 1,
  page_size: 20,
})

const replayVisible = ref(false)
const replayLoading = ref(false)
const replayTitle = ref('')
const replayCast = ref('')
const replayFormat = ref('text')

const statusOptions = [
  { label: '进行中', value: 'active' },
  { label: '已结束', value: 'closed' },
  { label: '已阻断', value: 'blocked' },
]

function formatTime(value?: string) {
  return formatLocalDateTime(value)
}

function statusLabel(status: string) {
  return statusOptions.find((s) => s.value === status)?.label || status
}

function formatLabel(format?: string) {
  if (format === 'asciicast') return '视频回放'
  if (format === 'text') return '文本(旧)'
  return '-'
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
    if (filters.value.user_id) params.user_id = filters.value.user_id
    if (filters.value.host_id) params.host_id = filters.value.host_id
    if (filters.value.status) params.status = filters.value.status
    const { data } = await securityApi.sessions(params)
    records.value = data.items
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

async function openReplay(row: TerminalSessionRecord) {
  replayVisible.value = true
  replayLoading.value = true
  replayTitle.value = `${row.username || row.user_id} @ ${row.host_name || row.host_id}`
  replayCast.value = ''
  replayFormat.value = row.recording_format || 'text'
  try {
    const { data } = await securityApi.getSession(row.id)
    replayCast.value = data.transcript || ''
    replayFormat.value = data.recording_format || 'text'
  } finally {
    replayLoading.value = false
  }
}

function onReplayClosed() {
  replayCast.value = ''
}

onMounted(async () => {
  await loadUsers()
  await load()
})
</script>

<template>
  <el-card>
    <p class="page-toolbar-hint" style="margin: 0 0 16px">
      WebSSH 会话审计录像，采用 Asciinema 格式录制，支持带时间轴的视频式终端回放（播放/暂停/进度条/倍速）。
    </p>
    <el-form :inline="true" class="filters" @submit.prevent="search">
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
      <el-form-item label="状态">
        <el-select v-model="filters.status" clearable placeholder="全部" style="width: 120px">
          <el-option v-for="s in statusOptions" :key="s.value" :label="s.label" :value="s.value" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="search">查询</el-button>
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="records" stripe>
      <el-table-column prop="id" label="ID" width="70" />
      <el-table-column prop="started_at" label="开始时间" width="170">
        <template #default="{ row }">{{ formatTime(row.started_at) }}</template>
      </el-table-column>
      <el-table-column prop="ended_at" label="结束时间" width="170">
        <template #default="{ row }">{{ formatTime(row.ended_at) }}</template>
      </el-table-column>
      <el-table-column prop="username" label="用户" width="110" />
      <el-table-column label="主机" width="140">
        <template #default="{ row }">{{ row.host_name || row.host_id }}</template>
      </el-table-column>
      <el-table-column prop="ip_address" label="来源 IP" width="130" />
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag
            :type="row.status === 'blocked' ? 'danger' : row.status === 'active' ? 'warning' : 'info'"
            size="small"
          >
            {{ statusLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="录像" width="100">
        <template #default="{ row }">{{ formatLabel(row.recording_format) }}</template>
      </el-table-column>
      <el-table-column label="大小" width="90">
        <template #default="{ row }">{{ row.transcript_size }} B</template>
      </el-table-column>
      <el-table-column label="操作" width="100" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" :disabled="!row.transcript_size" @click="openReplay(row)">
            回放
          </el-button>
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

  <el-dialog
    v-model="replayVisible"
    :title="`会话录像回放 - ${replayTitle}`"
    width="85%"
    top="4vh"
    destroy-on-close
    @closed="onReplayClosed"
  >
    <el-alert
      v-if="replayFormat === 'text' && !replayLoading"
      type="warning"
      :closable="false"
      show-icon
      title="该录像为旧版文本格式，无法视频回放，仅展示静态终端内容。"
      style="margin-bottom: 12px"
    />
    <div v-loading="replayLoading" class="replay-wrap">
      <TerminalCastPlayer v-if="replayCast && !replayLoading" :cast="replayCast" :format="replayFormat" />
      <el-empty v-else-if="!replayLoading" description="暂无录像内容" />
    </div>
  </el-dialog>
</template>

<style scoped>
.filters { margin-bottom: 12px; }
.pager { margin-top: 16px; display: flex; justify-content: flex-end; }
.replay-wrap { min-height: 440px; }
</style>
