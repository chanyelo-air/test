<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Upload, View } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import {
  sqlRequestApi,
  type SqlChangeRequest,
  type SqlRequestInstance,
  type AssetGrantProject,
} from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const loading = ref(false)
const saving = ref(false)
const previewLoading = ref(false)
const uploadLoading = ref(false)
const dialogVisible = ref(false)
const detailVisible = ref(false)
const activeTab = ref<'mine' | 'pending' | 'all'>('mine')
const requests = ref<SqlChangeRequest[]>([])
const projects = ref<AssetGrantProject[]>([])
const instances = ref<SqlRequestInstance[]>([])
const detailRow = ref<SqlChangeRequest | null>(null)
const previewData = ref<Record<string, unknown> | null>(null)

const approveDialogVisible = ref(false)
const approveSaving = ref(false)
const approveTarget = ref<SqlChangeRequest | null>(null)
const approveForm = ref({ comment: '', delete_confirmed: false })

const form = ref({
  project_id: null as number | null,
  instance_id: null as number | null,
  batch_instance_ids: [] as number[],
  db_name: '',
  sql_text: '',
  rollback_sql: '',
  reason: '',
  execute_at: null as Date | null,
})

const canSubmit = computed(() => auth.hasPermission('sql_ticket:submit'))
const canApprove = computed(() => auth.hasPermission('sql_ticket:approve'))

const statusLabel: Record<string, string> = {
  pending: '待审批',
  scheduled: '待执行',
  executed: '已执行',
  failed: '执行失败',
  rejected: '已驳回',
  cancelled: '已撤销',
}

const statusType: Record<string, 'warning' | 'success' | 'danger' | 'info'> = {
  pending: 'warning',
  scheduled: 'info',
  executed: 'success',
  failed: 'danger',
  rejected: 'danger',
  cancelled: 'info',
}

const riskLabel: Record<string, string> = {
  dml: 'DML',
  delete: 'DELETE',
  batch: '批量',
}

const riskType: Record<string, 'info' | 'warning' | 'danger'> = {
  dml: 'info',
  delete: 'danger',
  batch: 'warning',
}

function formatTime(value?: string | null) {
  const text = formatLocalDateTime(value)
  return text === '-' ? '—' : text
}

function applicantLabel(row: SqlChangeRequest) {
  const name = row.applicant_display_name || row.applicant_name
  return name ? `${row.applicant_name} (${name})` : row.applicant_name || `#${row.applicant_id}`
}

function instanceSummary(row: SqlChangeRequest) {
  const labels = row.batch_instance_labels?.length
    ? row.batch_instance_labels
    : [row.instance_name || `#${row.instance_id}`]
  return labels.join('、')
}

async function loadProjects() {
  const { data } = await sqlRequestApi.projects()
  projects.value = data
}

async function loadInstances(projectId: number | null) {
  if (!projectId) {
    instances.value = []
    return
  }
  const { data } = await sqlRequestApi.instances(projectId)
  instances.value = data
}

async function load() {
  loading.value = true
  try {
    const { data } = await sqlRequestApi.list(activeTab.value)
    requests.value = data
  } finally {
    loading.value = false
  }
}

function openDialog(prefill?: Partial<typeof form.value>) {
  form.value = {
    project_id: prefill?.project_id ?? projects.value[0]?.id ?? null,
    instance_id: prefill?.instance_id ?? null,
    batch_instance_ids: prefill?.batch_instance_ids ?? [],
    db_name: prefill?.db_name ?? '',
    sql_text: prefill?.sql_text ?? '',
    rollback_sql: prefill?.rollback_sql ?? '',
    reason: prefill?.reason ?? '',
    execute_at: prefill?.execute_at ?? null,
  }
  if (form.value.project_id) loadInstances(form.value.project_id)
  dialogVisible.value = true
}

async function submitRequest() {
  if (!form.value.project_id || !form.value.instance_id) {
    ElMessage.warning('请选择项目与数据库实例')
    return
  }
  if (!form.value.sql_text.trim()) {
    ElMessage.warning('请填写 SQL')
    return
  }
  if (!form.value.reason.trim()) {
    ElMessage.warning('请填写申请理由')
    return
  }
  saving.value = true
  try {
    await sqlRequestApi.create({
      project_id: form.value.project_id,
      instance_id: form.value.instance_id,
      batch_instance_ids: form.value.batch_instance_ids,
      db_name: form.value.db_name.trim() || null,
      sql_text: form.value.sql_text,
      rollback_sql: form.value.rollback_sql.trim() || null,
      reason: form.value.reason.trim(),
      execute_at: form.value.execute_at ? form.value.execute_at.toISOString() : null,
      source: 'ticket_page',
    })
    ElMessage.success('SQL 工单已提交')
    dialogVisible.value = false
    await load()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '提交失败')
  } finally {
    saving.value = false
  }
}

async function onUploadSql(file: File) {
  uploadLoading.value = true
  try {
    const { data } = await sqlRequestApi.uploadSql(file)
    form.value.sql_text = data.sql_text
    ElMessage.success(`已导入 ${data.filename || '文件'}`)
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '导入失败')
  } finally {
    uploadLoading.value = false
  }
  return false
}

function openDetail(row: SqlChangeRequest) {
  detailRow.value = row
  previewData.value = row.preview_result as Record<string, unknown> | null
  detailVisible.value = true
}

async function loadPreview(row: SqlChangeRequest) {
  previewLoading.value = true
  try {
    const { data } = await sqlRequestApi.preview(row.id)
    previewData.value = data
    if (detailRow.value?.id === row.id) detailRow.value = { ...detailRow.value, preview_result: data }
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '预览失败')
  } finally {
    previewLoading.value = false
  }
}

function approveRow(row: SqlChangeRequest) {
  approveTarget.value = row
  approveForm.value = { comment: '', delete_confirmed: false }
  approveDialogVisible.value = true
}

async function confirmApprove() {
  if (!approveTarget.value) return
  if (approveTarget.value.risk_level === 'delete' && !approveForm.value.delete_confirmed) {
    ElMessage.warning('DELETE 语句须确认影响范围')
    return
  }
  approveSaving.value = true
  try {
    await sqlRequestApi.approve(approveTarget.value.id, {
      comment: approveForm.value.comment || undefined,
      delete_confirmed: approveForm.value.delete_confirmed,
    })
    ElMessage.success('已通过')
    approveDialogVisible.value = false
    await load()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '审批失败')
  } finally {
    approveSaving.value = false
  }
}

async function rejectRow(row: SqlChangeRequest) {
  const { value } = await ElMessageBox.prompt('驳回意见（可选）', '驳回 SQL 工单', {
    confirmButtonText: '驳回',
    cancelButtonText: '取消',
    inputType: 'textarea',
  }).catch(() => ({ value: null }))
  if (value === null) return
  try {
    await sqlRequestApi.reject(row.id, { comment: value || undefined })
    ElMessage.success('已驳回')
    await load()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '操作失败')
  }
}

async function cancelRow(row: SqlChangeRequest) {
  await ElMessageBox.confirm('确定撤销该 SQL 工单？', '撤销申请', { type: 'warning' })
  try {
    await sqlRequestApi.cancel(row.id)
    ElMessage.success('已撤销')
    await load()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } } }
    ElMessage.error(err?.response?.data?.detail || '撤销失败')
  }
}

function viewAudit(row: SqlChangeRequest) {
  router.push({ path: '/security/sql-audit', query: { ticket_id: String(row.id) } })
}

watch(activeTab, () => load())
watch(() => form.value.project_id, (pid) => {
  form.value.instance_id = null
  form.value.batch_instance_ids = []
  loadInstances(pid)
})

watch(
  () => route.query.open,
  (open) => {
    if (open === '1' && canSubmit.value) {
      openDialog({
        instance_id: route.query.instance_id ? Number(route.query.instance_id) : null,
        project_id: route.query.project_id ? Number(route.query.project_id) : null,
        db_name: typeof route.query.db_name === 'string' ? route.query.db_name : '',
        sql_text: typeof route.query.sql === 'string' ? route.query.sql : '',
      })
      router.replace({ query: {} })
    }
  },
  { immediate: true },
)

onMounted(async () => {
  await Promise.all([loadProjects(), load()])
})
</script>

<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>SQL 工单</h1>
        <p>MySQL / PostgreSQL DML 变更审批，通过后平台立即代执行（支持定时与批量实例）</p>
      </div>
      <div class="page-actions">
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button v-if="canSubmit" type="primary" :icon="Plus" @click="openDialog()">新建 SQL 工单</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <el-tabs v-model="activeTab">
        <el-tab-pane label="我的申请" name="mine" />
        <el-tab-pane v-if="canApprove" label="待审批" name="pending" />
        <el-tab-pane v-if="canApprove" label="全部工单" name="all" />
      </el-tabs>

      <el-table v-loading="loading" :data="requests" stripe empty-text="暂无 SQL 工单">
        <el-table-column prop="id" label="ID" width="70" />
        <el-table-column v-if="activeTab !== 'mine'" label="申请人" min-width="140">
          <template #default="{ row }">{{ applicantLabel(row) }}</template>
        </el-table-column>
        <el-table-column label="项目" width="100">
          <template #default="{ row }">{{ row.project_name || '—' }}</template>
        </el-table-column>
        <el-table-column label="实例" min-width="140">
          <template #default="{ row }">{{ instanceSummary(row) }}</template>
        </el-table-column>
        <el-table-column label="SQL 摘要" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">{{ row.sql_preview }}</template>
        </el-table-column>
        <el-table-column label="风险" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="riskType[row.risk_level]">{{ riskLabel[row.risk_level] || row.risk_level }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="理由" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.reason }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="statusType[row.status]">{{ statusLabel[row.status] }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="计划执行" width="160">
          <template #default="{ row }">{{ row.execute_at ? formatTime(row.execute_at) : '—' }}</template>
        </el-table-column>
        <el-table-column label="提交时间" width="160">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="220" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDetail(row)">详情</el-button>
            <template v-if="row.status === 'pending'">
              <template v-if="canApprove && activeTab !== 'mine'">
                <el-button link type="success" @click="approveRow(row)">通过</el-button>
                <el-button link type="danger" @click="rejectRow(row)">驳回</el-button>
              </template>
              <el-button
                v-if="canSubmit && row.applicant_id === auth.user?.id && activeTab === 'mine'"
                link type="warning"
                @click="cancelRow(row)"
              >
                撤销
              </el-button>
            </template>
            <el-button
              v-if="row.status === 'scheduled' && canSubmit && row.applicant_id === auth.user?.id"
              link type="warning"
              @click="cancelRow(row)"
            >
              撤销
            </el-button>
            <el-button v-if="row.status === 'executed'" link @click="viewAudit(row)">审计</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>

  <el-dialog v-model="dialogVisible" title="提交 SQL 工单" width="720px" destroy-on-close>
    <el-form label-width="108px">
      <el-form-item label="项目" required>
        <el-select v-model="form.project_id" placeholder="选择项目" style="width: 100%">
          <el-option v-for="p in projects" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="主实例" required>
        <el-select v-model="form.instance_id" placeholder="选择实例" style="width: 100%">
          <el-option
            v-for="i in instances"
            :key="i.id"
            :label="`${i.name} (${i.db_type})`"
            :value="i.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="批量实例">
        <el-select v-model="form.batch_instance_ids" multiple placeholder="可选，同一 SQL 在多个实例执行" style="width: 100%">
          <el-option
            v-for="i in instances.filter(x => x.id !== form.instance_id)"
            :key="i.id"
            :label="i.name"
            :value="i.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="目标库名">
        <el-input v-model="form.db_name" placeholder="留空使用实例默认库" />
      </el-form-item>
      <el-form-item label="SQL" required>
        <el-input v-model="form.sql_text" type="textarea" :rows="8" placeholder="INSERT / UPDATE / DELETE / REPLACE" />
        <div class="upload-row">
          <el-upload :show-file-list="false" accept=".sql,.txt" :before-upload="onUploadSql">
            <el-button :loading="uploadLoading" :icon="Upload" size="small">上传 SQL 文件</el-button>
          </el-upload>
          <span class="hint">支持 .sql / .txt，UTF-8 或 GBK</span>
        </div>
      </el-form-item>
      <el-form-item label="回滚 SQL">
        <el-input v-model="form.rollback_sql" type="textarea" :rows="3" placeholder="可选，仅记录不自动执行" />
      </el-form-item>
      <el-form-item label="计划执行">
        <el-date-picker
          v-model="form.execute_at"
          type="datetime"
          placeholder="留空则审批后立即执行"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item label="申请理由" required>
        <el-input v-model="form.reason" type="textarea" :rows="2" maxlength="500" show-word-limit />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submitRequest">提交</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="approveDialogVisible" title="审批 SQL 工单" width="520px" destroy-on-close>
    <p v-if="approveTarget" class="approve-sql">{{ approveTarget.sql_preview }}</p>
    <el-form label-width="100px">
      <el-form-item v-if="approveTarget?.risk_level === 'delete'" label="DELETE 确认">
        <el-checkbox v-model="approveForm.delete_confirmed">我已确认影响范围</el-checkbox>
      </el-form-item>
      <el-form-item label="审批意见">
        <el-input v-model="approveForm.comment" type="textarea" :rows="3" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="approveDialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="approveSaving" @click="confirmApprove">通过并执行</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="detailVisible" title="SQL 工单详情" size="560px">
    <template v-if="detailRow">
      <el-descriptions :column="1" border size="small">
        <el-descriptions-item label="状态">{{ statusLabel[detailRow.status] }}</el-descriptions-item>
        <el-descriptions-item label="实例">{{ instanceSummary(detailRow) }}</el-descriptions-item>
        <el-descriptions-item label="目标库">{{ detailRow.db_name || '—' }}</el-descriptions-item>
        <el-descriptions-item label="风险">{{ riskLabel[detailRow.risk_level] }}</el-descriptions-item>
        <el-descriptions-item label="理由">{{ detailRow.reason }}</el-descriptions-item>
        <el-descriptions-item v-if="detailRow.execute_at" label="计划执行">{{ formatTime(detailRow.execute_at) }}</el-descriptions-item>
        <el-descriptions-item v-if="detailRow.approver_name" label="审批人">{{ detailRow.approver_name }}</el-descriptions-item>
        <el-descriptions-item v-if="detailRow.approve_comment" label="审批意见">{{ detailRow.approve_comment }}</el-descriptions-item>
      </el-descriptions>
      <div class="detail-block">
        <div class="detail-head">
          <span>SQL</span>
          <el-button link type="primary" :icon="View" :loading="previewLoading" @click="loadPreview(detailRow)">EXPLAIN 预览</el-button>
        </div>
        <pre class="sql-block">{{ detailRow.sql_text }}</pre>
      </div>
      <div v-if="detailRow.rollback_sql" class="detail-block">
        <div class="detail-head"><span>回滚 SQL</span></div>
        <pre class="sql-block">{{ detailRow.rollback_sql }}</pre>
      </div>
      <div v-if="previewData" class="detail-block">
        <div class="detail-head"><span>EXPLAIN 预览</span></div>
        <pre class="sql-block">{{ JSON.stringify(previewData, null, 2) }}</pre>
      </div>
      <div v-if="detailRow.execution_result" class="detail-block">
        <div class="detail-head"><span>执行结果</span></div>
        <pre class="sql-block">{{ JSON.stringify(detailRow.execution_result, null, 2) }}</pre>
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.upload-row {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 8px;
}
.hint { font-size: 12px; color: var(--el-text-color-secondary); }
.approve-sql {
  font-family: var(--el-font-family-monospace);
  font-size: 12px;
  background: var(--el-fill-color-light);
  padding: 8px 12px;
  border-radius: 4px;
  margin-bottom: 16px;
  word-break: break-all;
}
.detail-block { margin-top: 16px; }
.detail-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  font-weight: 600;
}
.sql-block {
  margin: 0;
  padding: 12px;
  background: var(--el-fill-color-light);
  border-radius: 4px;
  font-size: 12px;
  line-height: 1.5;
  overflow: auto;
  max-height: 280px;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
