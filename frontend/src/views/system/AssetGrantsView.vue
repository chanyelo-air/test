<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Plus, Refresh, Search } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import {
  cmdbApi,
  rbacApi,
  type AssetGrant,
  type AssetGrantAction,
  type AssetGrantProject,
  type AssetGrantResources,
  type RbacRole,
  type RbacUser,
} from '@/api'

const auth = useAuthStore()
const grants = ref<AssetGrant[]>([])
const roles = ref<RbacRole[]>([])
const users = ref<RbacUser[]>([])
const projects = ref<AssetGrantProject[]>([])
const actionsByTarget = ref<Record<string, AssetGrantAction[]>>({})
const resources = ref<AssetGrantResources | null>(null)
const loading = ref(false)
const saving = ref(false)
const resourcesLoading = ref(false)
const dialogVisible = ref(false)

const filters = ref({
  keyword: '',
  granteeType: '',
  targetType: '',
  projectId: null as number | null,
})

const form = ref({
  project_id: null as number | null,
  grantee_type: 'role' as 'role' | 'user',
  grantee_id: null as number | null,
  target_host_ids: [] as number[],
  target_app_ids: [] as number[],
  target_job_ids: [] as number[],
  allow_actions: ['ssh_login', 'execute_script'] as string[],
})

const targetTypeOptions = [
  { value: 'app', label: '应用' },
  { value: 'host', label: '主机' },
  { value: 'job', label: '脚本' },
]

const canManage = computed(() => auth.hasPermission('asset_grant:manage'))
const showHostActions = computed(() => form.value.target_host_ids.length > 0)

const roleMap = computed(() => new Map(roles.value.map((r) => [r.id, r.name])))
const userMap = computed(() => new Map(users.value.map((u) => [u.id, u.username])))

const granteeOptions = computed(() => {
  if (form.value.grantee_type === 'user') {
    return users.value.map((u) => ({
      id: u.id,
      label: `${u.username}${u.display_name ? ` (${u.display_name})` : ''}`,
    }))
  }
  return roles.value.map((r) => ({ id: r.id, label: r.name }))
})

const hostActionOptions = computed(() => actionsByTarget.value.host || [])

const selectedTargetCount = computed(
  () =>
    form.value.target_host_ids.length +
    form.value.target_app_ids.length +
    form.value.target_job_ids.length,
)

const filteredGrants = computed(() => {
  const kw = filters.value.keyword.trim().toLowerCase()
  return grants.value.filter((g) => {
    if (filters.value.granteeType && g.grantee_type !== filters.value.granteeType) return false
    if (filters.value.targetType && g.target_type !== filters.value.targetType) return false
    if (filters.value.projectId && g.project_id !== filters.value.projectId) return false
    if (!kw) return true
    const text = [
      granteeLabel(g),
      g.target_label || targetLabel(g),
      g.project_name || '',
      displayActions(g).join(' '),
    ]
      .join(' ')
      .toLowerCase()
    return text.includes(kw)
  })
})

function granteeLabel(row: AssetGrant) {
  const name =
    row.grantee_type === 'role'
      ? roleMap.value.get(row.grantee_id)
      : userMap.value.get(row.grantee_id)
  const typeLabel = row.grantee_type === 'role' ? '角色' : '用户'
  return name ? `${typeLabel} · ${name}` : `${typeLabel} #${row.grantee_id}`
}

function targetLabel(row: AssetGrant) {
  if (row.target_label) return row.target_label
  const map: Record<string, string> = { host: '主机', app: '应用', job: '脚本' }
  return map[row.target_type] || row.target_type
}

function targetTypeLabel(type: string) {
  const map: Record<string, string> = {
    project: '项目',
    node: '目录',
    host: '主机',
    app: '应用',
    job: '脚本',
  }
  return map[type] || type
}

function actionLabel(action: string) {
  const hit = hostActionOptions.value.find((a) => a.value === action)
  return hit?.label || action
}

function displayActions(row: AssetGrant) {
  if (row.target_type === 'host') {
    return (row.allow_actions || []).map((a) => actionLabel(a))
  }
  return ['资源范围']
}

async function loadResources(projectId: number) {
  resourcesLoading.value = true
  try {
    const res = await cmdbApi.assetGrantResources(projectId)
    resources.value = res.data
  } catch (e: any) {
    resources.value = null
    ElMessage.error(e?.response?.data?.detail || '加载项目资源失败')
  } finally {
    resourcesLoading.value = false
  }
}

function resetForm() {
  const projectId = projects.value[0]?.id ?? null
  form.value = {
    project_id: projectId,
    grantee_type: 'role',
    grantee_id: roles.value[0]?.id ?? null,
    target_host_ids: [],
    target_app_ids: [],
    target_job_ids: [],
    allow_actions: ['ssh_login', 'execute_script'],
  }
  if (projectId) loadResources(projectId)
}

async function load() {
  loading.value = true
  try {
    const [g, r, u, p, actions] = await Promise.all([
      cmdbApi.assetGrants(),
      rbacApi.roles(),
      rbacApi.users(),
      cmdbApi.assetGrantProjects(),
      cmdbApi.assetGrantActions(),
    ])
    grants.value = g.data
    roles.value = r.data
    users.value = u.data
    projects.value = p.data
    actionsByTarget.value = actions.data
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载资产授权失败')
  } finally {
    loading.value = false
  }
}

function openDialog() {
  resetForm()
  dialogVisible.value = true
}

async function create() {
  if (!form.value.grantee_id) {
    ElMessage.warning('请选择授权对象')
    return
  }
  if (!form.value.project_id) {
    ElMessage.warning('请选择项目')
    return
  }
  if (!selectedTargetCount.value) {
    ElMessage.warning('请至少选择一个授权目标')
    return
  }
  if (form.value.target_host_ids.length && !form.value.allow_actions.length) {
    ElMessage.warning('已选择主机，请至少选择一项主机操作')
    return
  }
  saving.value = true
  try {
    const { data } = await cmdbApi.createAssetGrantsBatch({
      grantee_type: form.value.grantee_type,
      grantee_id: form.value.grantee_id,
      target_host_ids: form.value.target_host_ids,
      target_app_ids: form.value.target_app_ids,
      target_job_ids: form.value.target_job_ids,
      allow_actions: form.value.allow_actions,
    })
    ElMessage.success(`已创建 ${data.length} 条资产授权`)
    dialogVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '创建失败')
  } finally {
    saving.value = false
  }
}

async function removeGrant(row: AssetGrant) {
  try {
    await ElMessageBox.confirm(`确定删除授权「${row.target_label || targetLabel(row)}」？`, '删除确认', {
      type: 'warning',
    })
    await cmdbApi.deleteAssetGrant(row.id)
    ElMessage.success('已删除')
    await load()
  } catch (e: any) {
    if (e !== 'cancel') {
      ElMessage.error(e?.response?.data?.detail || '删除失败')
    }
  }
}

function onGranteeTypeChange() {
  form.value.grantee_id = granteeOptions.value[0]?.id ?? null
}

function onProjectChange(projectId: number | null) {
  form.value.target_host_ids = []
  form.value.target_app_ids = []
  form.value.target_job_ids = []
  if (projectId) {
    loadResources(projectId)
  } else {
    resources.value = null
  }
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>资产授权</h1>
        <p>
          指定可访问的主机、应用、脚本资源范围；能否查看/管理应用、发布流水线、执行脚本由
          <strong>角色权限</strong> 控制
        </p>
      </div>
      <div class="page-actions">
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button v-if="canManage" type="primary" :icon="Plus" @click="openDialog">新建授权</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-form :inline="true" class="filters" @submit.prevent>
        <el-form-item label="搜索">
          <el-input
            v-model="filters.keyword"
            :prefix-icon="Search"
            clearable
            placeholder="授权对象 / 目标"
            style="width: 240px"
          />
        </el-form-item>
        <el-form-item label="项目">
          <el-select v-model="filters.projectId" clearable placeholder="全部" style="width: 160px">
            <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="对象类型">
          <el-select v-model="filters.granteeType" clearable placeholder="全部" style="width: 110px">
            <el-option label="角色" value="role" />
            <el-option label="用户" value="user" />
          </el-select>
        </el-form-item>
        <el-form-item label="目标类型">
          <el-select v-model="filters.targetType" clearable placeholder="全部" style="width: 110px">
            <el-option v-for="t in targetTypeOptions" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
        </el-form-item>
      </el-form>

      <el-table v-loading="loading" :data="filteredGrants" stripe empty-text="暂无授权记录">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column label="授权对象" min-width="160">
          <template #default="{ row }">{{ granteeLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="所属项目" min-width="120">
          <template #default="{ row }">{{ row.project_name || '—' }}</template>
        </el-table-column>
        <el-table-column label="类型" width="80">
          <template #default="{ row }">
            <el-tag size="small" type="info">{{ targetTypeLabel(row.target_type) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="授权目标" min-width="240">
          <template #default="{ row }">{{ row.target_label || targetLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="范围 / 操作" min-width="160">
          <template #default="{ row }">
            <template v-if="row.target_type === 'host'">
              <el-tag
                v-for="a in row.allow_actions"
                :key="a"
                size="small"
                class="tag-gap"
                type="success"
              >
                {{ actionLabel(a) }}
              </el-tag>
            </template>
            <el-tag v-else size="small" type="info">资源范围</el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="canManage" label="操作" width="80" fixed="right">
          <template #default="{ row }">
            <el-button link type="danger" :icon="Delete" @click="removeGrant(row)" />
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>

  <el-dialog v-model="dialogVisible" title="新建资产授权" width="640px" destroy-on-close>
    <el-alert
      type="info"
      :closable="false"
      show-icon
      class="scope-hint"
      title="资产授权仅划定资源范围。应用/脚本的查看、管理、发布、执行请在「角色权限」中配置。"
    />
    <el-form label-width="92px" class="grant-form">
      <el-form-item label="所属项目" required>
        <el-select
          v-model="form.project_id"
          filterable
          placeholder="选择项目"
          style="width: 100%"
          @change="onProjectChange"
        >
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="授权对象" required>
        <div class="inline-pair">
          <el-select v-model="form.grantee_type" style="width: 100px" @change="onGranteeTypeChange">
            <el-option label="角色" value="role" />
            <el-option label="用户" value="user" />
          </el-select>
          <el-select
            v-model="form.grantee_id"
            filterable
            placeholder="选择对象"
            style="flex: 1; min-width: 0"
          >
            <el-option v-for="item in granteeOptions" :key="item.id" :label="item.label" :value="item.id" />
          </el-select>
        </div>
      </el-form-item>
      <el-form-item label="应用" class="resource-block">
        <el-select
          v-model="form.target_app_ids"
          v-loading="resourcesLoading"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          placeholder="可多选，不选则跳过"
          style="width: 100%"
        >
          <el-option
            v-for="a in resources?.apps || []"
            :key="a.id"
            :label="a.env_names?.length ? `${a.name}（${a.env_names.join('、')}）` : a.name"
            :value="a.id"
          >
            <div class="resource-option">
              <span>{{ a.name }}</span>
              <span v-if="a.env_names?.length" class="resource-meta">环境：{{ a.env_names.join('、') }}</span>
            </div>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item label="主机" class="resource-block">
        <el-select
          v-model="form.target_host_ids"
          v-loading="resourcesLoading"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          placeholder="可多选，不选则跳过"
          style="width: 100%"
        >
          <el-option
            v-for="h in resources?.hosts || []"
            :key="h.id"
            :label="`${h.name} · ${h.ip}`"
            :value="h.id"
          >
            <div class="resource-option">
              <span>{{ h.name }}</span>
              <span class="resource-meta">{{ h.ip }} · {{ h.hostname }}</span>
            </div>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item label="脚本" class="resource-block">
        <el-select
          v-model="form.target_job_ids"
          v-loading="resourcesLoading"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          placeholder="可多选，不选则跳过"
          style="width: 100%"
        >
          <el-option v-for="j in resources?.jobs || []" :key="j.id" :label="j.name" :value="j.id">
            <div class="resource-option">
              <span>{{ j.name }}</span>
              <span v-if="j.script_preview" class="resource-meta">{{ j.script_preview }}</span>
            </div>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item v-if="showHostActions" label="主机操作" required>
        <el-checkbox-group v-model="form.allow_actions" class="action-group">
          <el-checkbox
            v-for="opt in hostActionOptions"
            :key="opt.value"
            :label="opt.value"
            class="action-item"
          >
            <span class="action-label">{{ opt.label }}</span>
            <span class="action-desc">{{ opt.desc }}</span>
          </el-checkbox>
        </el-checkbox-group>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!selectedTargetCount" @click="create">
        创建 {{ selectedTargetCount ? `(${selectedTargetCount})` : '' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.filters {
  margin-bottom: 4px;
}

.scope-hint {
  margin-bottom: 16px;
}

.grant-form {
  margin-top: 4px;
}

.resource-block {
  margin-bottom: 4px;
}

.tag-gap {
  margin: 2px 6px 2px 0;
}

.inline-pair {
  display: flex;
  gap: 10px;
  width: 100%;
}

.action-group {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.action-item {
  margin: 0 !important;
  height: auto;
  align-items: flex-start;
}

.action-item :deep(.el-checkbox__label) {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
}

.action-label {
  font-size: 13px;
  color: var(--op-text);
}

.action-desc {
  font-size: 12px;
  color: var(--op-text-muted);
}

.resource-option {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
  padding: 2px 0;
}

.resource-meta {
  font-size: 12px;
  color: var(--op-text-muted);
}
</style>
