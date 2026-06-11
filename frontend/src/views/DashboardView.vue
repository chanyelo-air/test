<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { FolderOpened, Monitor, Key, Grid } from '@element-plus/icons-vue'
import { dashboardApi, type DashboardStats } from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const router = useRouter()
const loading = ref(true)
const stats = ref<DashboardStats | null>(null)

const statCards = [
  { key: 'project_count', title: '项目', sub: '活跃项目', icon: FolderOpened, color: '#2563eb', bg: '#eff6ff', path: '/system/settings?tab=projects' },
  { key: 'host_count', title: 'CMDB 主机', sub: '可访问主机', icon: Monitor, color: '#059669', bg: '#ecfdf5', path: '/cmdb/tree' },
  { key: 'app_count', title: '应用', sub: '项目内应用', icon: Grid, color: '#7c3aed', bg: '#f5f3ff', path: '/projects/apps' },
  { key: 'credential_count', title: '凭证', sub: 'SSH 凭证数', icon: Key, color: '#d97706', bg: '#fffbeb', path: '/cmdb/credentials' },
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

function statusTagType(status: string) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'partial') return 'warning'
  if (['running', 'queued', 'pending'].includes(status)) return 'primary'
  return 'info'
}

function formatTime(value: string) {
  return formatLocalDateTime(value)
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="dashboard">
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
        <el-card>
          <template #header>
            <span class="section-title">主机连通性</span>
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
            <div class="metric-item">
              <span class="metric-num primary">
                {{ stats?.host_online_rate != null ? `${Math.round(stats.host_online_rate * 100)}%` : '-' }}
              </span>
              <span class="metric-label">在线率</span>
            </div>
          </div>
        </el-card>
      </el-col>
    </el-row>

    <el-row :gutter="16" class="section-row">
      <el-col :xs="24" :lg="12">
        <el-card>
          <template #header>
            <span class="section-title">发布流水线（近 7 天）</span>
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
            <span class="section-title">批量作业（近 7 天）</span>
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
        <el-card>
          <template #header>
            <div class="card-header">
              <span class="section-title">最近发布</span>
              <el-button link type="primary" @click="router.push('/projects/pipeline')">查看全部</el-button>
            </div>
          </template>
          <el-table :data="stats?.recent_pipeline_runs || []" stripe size="small" empty-text="暂无发布记录">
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
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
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
          <el-table :data="stats?.recent_job_runs || []" stripe size="small" empty-text="暂无作业记录">
            <el-table-column prop="name" label="名称" />
            <el-table-column prop="host_count" label="主机" width="70" />
            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="时间" width="160">
              <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
            </el-table-column>
          </el-table>
        </el-card>
      </el-col>
    </el-row>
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
  color: #059669;
}

.metric-num.danger {
  color: #dc2626;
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
</style>
