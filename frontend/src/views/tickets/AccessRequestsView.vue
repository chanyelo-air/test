<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import {
  accessRequestApi,
  type AccessRequest,
  type AssetGrantAction,
  type AssetGrantProject,
  type AssetGrantResources,
} from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const auth = useAuthStore()
const loading = ref(false)
const saving = ref(false)
const resourcesLoading = ref(false)
const dialogVisible = ref(false)
const activeTab = ref<'mine' | 'pending' | 'all'>('mine')
const requests = ref<AccessRequest[]>([])
const projects = ref<AssetGrantProject[]>([])
const resources = ref<AssetGrantResources | null>(null)
const hostActions = ref<AssetGrantAction[]>([])
const durationOptions = ref<Array<{ value: string; label: string }>>([])

const FALLBACK_DURATIONS = [
  { value: '1h', label: '1 小时' },
  { value: '2h', label: '2 小时' },
  { value: '4h', label: '4 小时' },
  { value: '8h', label: '8 小时' },
  { value: '1d', label: '1 天' },
  { value: '3d', label: '3 天' },
  { value: '7d', label: '7 天' },
  { value: '30d', label: '30 天' },
  { value: 'permanent', label: '永久' },
]

const durationSelectOptions = computed(() =>
  durationOptions.value.length ? durationOptions.value : FALLBACK_DURATIONS,
)

const approveDialogVisible = ref(false)
const approveSaving = ref(false)
const approveTarget = ref<AccessRequest | null>(null)
const approveForm = ref({
  duration: '1d',
  comment: '',
})

const form = ref({
  project_id: null as number | null,
  target_host_ids: [] as number[],
  target_app_ids: [] as number[],
  allow_actions: ['ssh_login'] as string[],
  reason: '',
})

const canSubmit = computed(() => auth.hasPermission('ticket:submit'))
const canApprove = computed(() => auth.hasPermission('ticket:approve'))

const statusLabel: Record<string, string> = {
  pending: '待审批',
  approved: '已通过',
  rejected: '已驳回',
  cancelled: '已撤销',
}

const statusType: Record<string, 'warning' | 'success' | 'danger' | 'info'> = {
  pending: 'warning',
  approved: 'success',
  rejected: 'danger',
  cancelled: 'info',
}

const actionLabelMap = computed(() => {
  const map = new Map<string, string>()
  for (const a of hostActions.value) map.set(a.value, a.label)
  return map
})

function formatTime(value?: string | null) {
  const text = formatLocalDateTime(value)
  return text === '-' ? '—' : text
}

function applicantLabel(row: AccessRequest) {
  const name = row.applicant_display_name || row.applicant_name
  return name ? `${row.applicant_name} (${name})` : row.applicant_name || `#${row.applicant_id}`
}

function targetsSummary(row: AccessRequest) {
  const parts: string[] = []
  if (row.target_host_labels?.length) parts.push(`主机: ${row.target_host_labels.join('、')}`)
  if (row.target_app_labels?.length) parts.push(`应用: ${row.target_app_labels.join('、')}`)
  return parts.join('；') || '—'
}

function hostActionsLabel(row: AccessRequest) {
  if (!row.allow_actions?.length) return '—'
  return row.allow_actions.map((a) => actionLabelMap.value.get(a) || a).join('、')
}

async function loadProjects() {
  const { data } = await accessRequestApi.projects()
  projects.value = data
}

function grantExpiryLabel(row: AccessRequest) {
  if (row.status !== 'approved') return '—'
  if (row.grant_duration === 'permanent' || !row.grant_expires_at) return '永久'
  return `至 ${formatTime(row.grant_expires_at)}`
}

async function loadHostActions() {
  const { data } = await accessRequestApi.hostActions()
  hostActions.value = data.host || []
}

async function loadDurationOptions() {
  if (!canApprove.value) return
  const { data } = await accessRequestApi.durations()
  durationOptions.value = data
}

async function loadResources(projectId: number | null) {
  if (!projectId) {
    resources.value = null
    return
  }
  resourcesLoading.value = true
  try {
    const { data } = await accessRequestApi.resources(projectId)
    resources.value = data
  } finally {
    resourcesLoading.value = false
  }
}

async function load() {
  loading.value = true
  try {
    const { data } = await accessRequestApi.list(activeTab.value)
    requests.value = data
  } finally {
    loading.value = false
  }
}

function openDialog() {
  form.value = {
    project_id: projects.value[0]?.id ?? null,
    target_host_ids: [],
    target_app_ids: [],
    allow_actions: ['ssh_login'],
    reason: '',
  }
  if (form.value.project_id) loadResources(form.value.project_id)
  dialogVisible.value = true
}

async function submitRequest() {
  if (!form.value.project_id) {
    ElMessage.warning('请选择项目')
    return
  }
  if (!form.value.target_host_ids.length && !form.value.target_app_ids.length) {
    ElMessage.warning('请至少选择一台主机或一个应用')
    return
  }
  if (form.value.target_host_ids.length && !form.value.allow_actions.length) {
    ElMessage.warning('请选择主机操作权限')
    return
  }
  if (!form.value.reason.trim()) {
    ElMessage.warning('请填写申请理由')
    return
  }
  saving.value = true
  try {
    await accessRequestApi.create({
      project_id: form.value.project_id,
      target_host_ids: form.value.target_host_ids,
      target_app_ids: form.value.target_app_ids,
      allow_actions: form.value.allow_actions,
      reason: form.value.reason.trim(),
    })
    ElMessage.success('工单已提交')
    dialogVisible.value = false
    activeTab.value = 'mine'
    await load()
  } finally {
    saving.value = false
  }
}

async function approveRow(row: AccessRequest) {
  approveTarget.value = row
  approveForm.value = { duration: '1d', comment: '' }
  approveDialogVisible.value = true
}

async function confirmApprove() {
  if (!approveTarget.value) return
  approveSaving.value = true
  try {
    await accessRequestApi.approve(approveTarget.value.id, {
      duration: approveForm.value.duration,
      comment: approveForm.value.comment.trim() || undefined,
    })
    ElMessage.success('已通过，资产授权已生效')
    approveDialogVisible.value = false
    await load()
  } finally {
    approveSaving.value = false
  }
}

async function rejectRow(row: AccessRequest) {
  const { value } = await ElMessageBox.prompt('请填写驳回原因', '驳回申请', {
    confirmButtonText: '驳回',
    cancelButtonText: '取消',
    inputPlaceholder: '驳回原因',
    inputValidator: (v) => !!(v && v.trim()) || '请填写驳回原因',
  }).catch(() => ({ value: null }))
  if (value === null) return
  await accessRequestApi.reject(row.id, { comment: value.trim() })
  ElMessage.success('已驳回')
  await load()
}

async function cancelRow(row: AccessRequest) {
  await ElMessageBox.confirm('确定撤销该工单？', '撤销申请', { type: 'warning' })
  await accessRequestApi.cancel(row.id)
  ElMessage.success('已撤销')
  await load()
}

watch(activeTab, () => load())

watch(
  () => form.value.project_id,
  (id) => {
    form.value.target_host_ids = []
    form.value.target_app_ids = []
    loadResources(id)
  },
)

onMounted(async () => {
  await Promise.all([loadProjects(), loadHostActions(), loadDurationOptions(), load()])
})
</script>

<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>权限工单</h1>
        <p>申请主机或应用访问权限，审批通过后自动写入资产授权</p>
      </div>
      <div class="page-actions">
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button v-if="canSubmit" type="primary" :icon="Plus" @click="openDialog">新建申请</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="我的申请" name="mine" />
        <el-tab-pane v-if="canApprove" label="待审批" name="pending" />
        <el-tab-pane v-if="canApprove" label="全部工单" name="all" />
      </el-tabs>

      <el-table v-loading="loading" :data="requests" stripe empty-text="暂无工单">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column v-if="activeTab !== 'mine'" label="申请人" min-width="140">
          <template #default="{ row }">{{ applicantLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="项目" min-width="100">
          <template #default="{ row }">{{ row.project_name || '—' }}</template>
        </el-table-column>
        <el-table-column label="申请资源" min-width="260">
          <template #default="{ row }">{{ targetsSummary(row) }}</template>
        </el-table-column>
        <el-table-column label="主机操作" min-width="140">
          <template #default="{ row }">{{ hostActionsLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="申请理由" min-width="160" show-overflow-tooltip>
          <template #default="{ row }">{{ row.reason }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType[row.status]">{{ statusLabel[row.status] }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="授权期限" width="170">
          <template #default="{ row }">{{ grantExpiryLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="提交时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="审批信息" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <template v-if="row.approver_name">
              {{ row.approver_name }}
              <span v-if="row.approve_comment"> · {{ row.approve_comment }}</span>
            </template>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <template v-if="canApprove && activeTab !== 'mine'">
                <el-button link type="success" @click="approveRow(row)">通过</el-button>
                <el-button link type="danger" @click="rejectRow(row)">驳回</el-button>
              </template>
              <el-button
                v-if="canSubmit && row.applicant_id === auth.user?.id && activeTab === 'mine'"
                link
                type="warning"
                @click="cancelRow(row)"
              >
                撤销
              </el-button>
            </template>
            <span v-else-if="row.status === 'approved' && row.grant_ids?.length" class="grant-hint">
              已授权 {{ row.grant_ids.length }} 项
              <template v-if="row.grant_duration_label"> · {{ row.grant_duration_label }}</template>
            </span>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>

  <el-dialog v-model="dialogVisible" title="申请权限" width="640px" destroy-on-close>
    <el-form label-width="96px">
      <el-form-item label="项目" required>
        <el-select v-model="form.project_id" placeholder="选择项目" style="width: 100%">
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="主机">
        <el-select
          v-model="form.target_host_ids"
          v-loading="resourcesLoading"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          placeholder="选择主机（可多选）"
          style="width: 100%"
          :disabled="!form.project_id"
        >
          <el-option
            v-for="h in resources?.hosts || []"
            :key="h.id"
            :label="`${h.name} (${h.ip})`"
            :value="h.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item v-if="form.target_host_ids.length" label="主机操作" required>
        <el-checkbox-group v-model="form.allow_actions">
          <el-checkbox v-for="a in hostActions" :key="a.value" :value="a.value">
            {{ a.label }}
            <span class="action-desc">（{{ a.desc }}）</span>
          </el-checkbox>
        </el-checkbox-group>
      </el-form-item>
      <el-form-item label="应用">
        <el-select
          v-model="form.target_app_ids"
          v-loading="resourcesLoading"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          placeholder="选择应用（可多选）"
          style="width: 100%"
          :disabled="!form.project_id"
        >
          <el-option
            v-for="a in resources?.apps || []"
            :key="a.id"
            :label="`${a.name}${a.env_names?.length ? ` (${a.env_names.join('、')})` : ''}`"
            :value="a.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="申请理由" required>
        <el-input
          v-model="form.reason"
          type="textarea"
          :rows="3"
          maxlength="500"
          show-word-limit
          placeholder="说明用途与期限，便于审批"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submitRequest">提交</el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="approveDialogVisible"
    title="通过申请"
    width="480px"
    destroy-on-close
    @closed="approveTarget = null"
  >
    <el-form label-width="96px">
      <el-form-item label="授权时长" required>
        <el-select v-model="approveForm.duration" placeholder="选择授权有效期" style="width: 100%">
          <el-option
            v-for="opt in durationSelectOptions"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <div class="form-hint">到期后对应资产授权自动失效（永久除外）</div>
      </el-form-item>
      <el-form-item label="审批意见">
        <el-input
          v-model="approveForm.comment"
          type="textarea"
          :rows="2"
          maxlength="200"
          show-word-limit
          placeholder="可选"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="approveDialogVisible = false">取消</el-button>
      <el-button type="success" :loading="approveSaving" @click="confirmApprove">确认通过</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.action-desc {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.grant-hint {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.form-hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
