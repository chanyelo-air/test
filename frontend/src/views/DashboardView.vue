<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { FolderOpened, Monitor, Key, Grid, Refresh, Promotion, Operation } from '@element-plus/icons-vue'
import { dashboardApi, type DashboardStats } from '@/api'

function timeAgo(dateStr: string): string {
  const now = Date.now()
  const then = new Date(dateStr).getTime()
  const diff = now - then
  const seconds = Math.floor(diff / 1000)
  if (seconds < 60) return '刚刚'
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}分钟前`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours}小时前`
  if (hours < 48) return '昨天'
  const d = new Date(dateStr)
  const month = (d.getMonth() + 1).toString().padStart(2, '0')
  const day = d.getDate().toString().padStart(2, '0')
  return `${month}-${day}`
}

const router = useRouter()
const loading = ref(true)
const refreshing = ref(false)
const stats = ref<DashboardStats | null>(null)

const statCards = [
  { key: 'project_count', title: '项目', sub: '活跃项目', icon: FolderOpened, color: '#2563eb', bg: '#eff6ff', path: '/system/settings?tab=projects' },
  { key: 'host_count', title: 'CMDB 主机', sub: '可访问主机', icon: Monitor, color: '#047857', bg: '#ecfdf5', path: '/cmdb/tree' },
  { key: 'app_count', title: '应用', sub: '项目内应用', icon: Grid, color: '#475569', bg: '#f1f5f9', path: '/projects/apps' },
  { key: 'credential_count', title: '凭证', sub: 'SSH 凭证数', icon: Key, color: '#b45309', bg: '#fffbeb', path: '/cmdb/credentials' },
] as const

async function load() {
  loading.value = true
  try {
    const { data } = await dashboardApi.stats()
    stats.value = data
  } finally {
    loading.value = false
  }
}

async function refresh() {
  refreshing.value = true
  try {
    const { data } = await dashboardApi.stats()
    stats.value = data
  } finally {
    refreshing.value = false
  }
}

function statusTagType(status: string) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'partial') return 'warning'
  if (['running', 'queued', 'pending'].includes(status)) return 'primary'
  return 'info'
}

onMounted(load)
</script>

<template>
  <div class="dashboard">
    <div class="page-header">
      <div>
        <h1>总览</h1>
        <p>项目资源、发布流水线与作业运行态势一览</p>
      </div>
      <div class="page-actions">
        <el-button :loading="refreshing" @click="refresh">
          <el-icon><Refresh /></el-icon>
          刷新数据
        </el-button>
      </div>
    </div>
    <template v-if="loading">
      <el-row :gutter="16">
        <el-col v-for="i in 4" :key="i" :xs="24" :sm="12" :lg="6">
          <div class="stat-skeleton"></div>
        </el-col>
      </el-row>
    </template>
    <template v-else>
    <el-row :gutter="16">
      <el-col v-for="card in statCards" :key="card.key" :xs="24" :sm="12" :lg="6">
        <div class="op-stat-card" @click="router.push(card.path)">
          <div class="stat-icon" :style="{ background: card.bg, color: card.color }">
            <el-icon><component :is="card.icon" /></el-icon>
          </div>
          <div class="stat-title">{{ card.title }}</div>
          <div class="stat-value">{{ stats?.[card.key] ?? '-' }}</div>
          <div class="stat-sub">{{ card.sub }}</div>
        </div>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="section-row">
      <el-col :xs="24" :lg="12">
        <el-card class="dash-glass-card">
          <template #header>
            <span class="section-title"><el-icon><Monitor /></el-icon> 主机连通性</span>
          </template>
          <div class="metric-row">
            <div class="metric-item">
              <span class="metric-num success">{{ stats?.host_online_count ?? 0 }}</span>
              <span class="metric-label">在线</span>
            </div>
            <div class="metric-item">
              <span class="metric-num danger">{{ stats?.host_offline_count ?? 0 }}</span>
              <span class="metric-label">离线</span>
            </div>
            <div class="metric-item">
              <span class="metric-num">{{ stats?.host_unknown_count ?? 0 }}</span>
              <span class="metric-label">未探测</span>
            </div>
            <div class="metric-item progress-ring">
              <el-progress type="circle" :percentage="stats?.host_online_rate != null ? Math.round(stats.host_online_rate * 100) : 0" :width="80" :stroke-width="6" />
              <span class="metric-label">在线率</span>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="section-row">
      <el-col :xs="24" :lg="12">
        <el-card class="dash-glass-card">
          <template #header>
            <span class="section-title"><el-icon><Promotion /></el-icon> 发布流水线（近 7 天）</span>
          </template>
          <div class="metric-row">
            <div class="metric-item">
              <span class="metric-num primary">{{ stats?.pipeline_running ?? 0 }}</span>
              <span class="metric-label">进行中</span>
            </div>
            <div class="metric-item">
              <span class="metric-num success">{{ stats?.pipeline_success_7d ?? 0 }}</span>
              <span class="metric-label">成功</span>
            </div>
            <div class="metric-item">
              <span class="metric-num danger">{{ stats?.pipeline_failed_7d ?? 0 }}</span>
              <span class="metric-label">失败</span>
            </div>
          </div>
        </el-card>
      </el-col>
      <el-col :xs="24" :lg="12">
        <el-card>
          <template #header>
            <span class="section-title"><el-icon><Operation /></el-icon> 批量作业（近 7 天）</span>
          </template>
          <div class="metric-row">
            <div class="metric-item">
              <span class="metric-num success">{{ stats?.job_success_7d ?? 0 }}</span>
              <span class="metric-label">成功/部分成功</span>
            </div>
            <div class="metric-item">
              <span class="metric-num danger">{{ stats?.job_failed_7d ?? 0 }}</span>
              <span class="metric-label">失败</span>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="section-row">
      <el-col :xs="24" :lg="12">
        <el-card class="dash-glass-card">
          <template #header>
            <div class="card-header">
              <span class="section-title">最近发布</span>
              <el-button link type="primary" @click="router.push('/projects/pipeline')">查看全部</el-button>
            </div>
          </template>
          <el-table :data="stats?.recent_pipeline_runs || []" stripe size="small">
            <template #empty>
              <el-empty description="暂无数据" :image-size="60">
                <template #image><el-icon :size="48"><FolderOpened /></el-icon></template>
              </el-empty>
            </template>
            <el-table-column label="应用/环境" min-width="140">
              <template #default="{ row }">{{ row.app_name }} / {{ row.env_name }}</template>
            </el-table-column>
            <el-table-column prop="image_tag" label="Tag" width="100" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="时间" width="160">
              <template #default="{ row }">{{ timeAgo(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
      <el-col :xs="24" :lg="12">
        <el-card>
          <template #header>
            <div class="card-header">
              <span class="section-title">最近作业</span>
              <el-button link type="primary" @click="router.push('/ops/jobs')">查看全部</el-button>
            </div>
          </template>
          <el-table :data="stats?.recent_job_runs || []" stripe size="small">
            <template #empty>
              <el-empty description="暂无数据" :image-size="60">
                <template #image><el-icon :size="48"><FolderOpened /></el-icon></template>
              </el-empty>
            </template>
            <el-table-column prop="name" label="名称" />
            <el-table-column prop="host_count" label="主机" width="70" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="时间" width="160">
              <template #default="{ row }">{{ timeAgo(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>
    </template>
  </div>
</template>

<style scoped>
.dashboard {
  min-height: 200px;
}

.section-row {
  margin-top: 16px;
}

.section-row .el-col {
  margin-bottom: 16px;
}

.section-title {
  font-weight: 600;
}

.dash-glass-card {
  transition: none;
}

.metric-row {
  display: flex;
  gap: 40px;
  padding: 4px 0;
}

.metric-item {
  display: flex;
  flex-direction: column;
  align-items: center;
}

.metric-num {
  font-size: 28px;
  font-weight: 700;
}

.metric-num.primary {
  color: var(--op-primary);
}

.metric-num.success {
  color: var(--el-color-success);
}

.metric-num.danger {
  color: var(--el-color-danger);
}

.metric-label {
  font-size: 12px;
  color: var(--op-text-secondary);
  margin-top: 4px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.stat-skeleton {
  height: 120px;
  border-radius: var(--op-radius-lg);
  background: var(--op-surface-muted);
  border: 1px solid var(--op-border);
  animation: pulse 1.5s infinite;
}

.progress-ring {
  gap: 8px;
}

.progress-ring :deep(.el-progress-circle__path) {
  stroke: var(--op-success) !important;
}

@keyframes pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

@media (prefers-reduced-motion: reduce) {
  .dash-glass-card:hover {
    transform: none;
  }
}
</style>
