<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  CRON_PRESETS,
  jobsApi,
  type JobHost,
  type JobRun,
  type JobSchedule,
  type JobTemplate,
} from '@/api'
import { useAuthStore } from '@/stores/auth'
import { formatLocalDateTime } from '@/utils/datetime'

const auth = useAuthStore()
const canExecute = computed(() => auth.hasPermission('job:execute'))

const activeTab = ref('tasks')
const hosts = ref<JobHost[]>([])
const templates = ref<JobTemplate[]>([])
const schedules = ref<JobSchedule[]>([])
const runs = ref<JobRun[]>([])
const scheduleDialogVisible = ref(false)
const editingSchedule = ref<JobSchedule | null>(null)
const scheduleSaving = ref(false)
const detailVisible = ref(false)
const detailRun = ref<JobRun | null>(null)

const scheduleForm = ref({
  name: '',
  description: '',
  template_id: null as number | null,
  script: '',
  host_ids: [] as number[],
  timeout_seconds: 120,
  cron_preset: '0 2 * * *',
  cron_expression: '0 2 * * *',
  timezone: 'Asia/Shanghai',
  is_enabled: true,
})

const scheduleNameById = computed(() => new Map(schedules.value.map((s) => [s.id, s.name])))

let pollTimer: ReturnType<typeof setInterval> | null = null

async function loadHosts() {
  const { data } = await jobsApi.hosts()
  hosts.value = data
}

async function loadTemplates() {
  const { data } = await jobsApi.templates()
  templates.value = data
}

async function loadSchedules() {
  const { data } = await jobsApi.schedules()
  schedules.value = data
}

async function loadRuns() {
  const { data } = await jobsApi.scheduleRuns()
  runs.value = data
}

async function loadAll() {
  await Promise.all([loadHosts(), loadTemplates(), loadSchedules(), loadRuns()])
}

function onScheduleTemplateSelect(id: number | null) {
  scheduleForm.value.template_id = id
  const tpl = templates.value.find((t) => t.id === id)
  if (tpl) {
    scheduleForm.value.script = tpl.script
    scheduleForm.value.timeout_seconds = tpl.timeout_seconds
  }
}

function onScheduleCronPresetChange(val: string) {
  if (val !== 'custom') {
    scheduleForm.value.cron_expression = val
  }
}

function openScheduleDialog(row?: JobSchedule) {
  editingSchedule.value = row || null
  if (row) {
    const preset = CRON_PRESETS.find((p) => p.value === row.cron_expression)
    scheduleForm.value = {
      name: row.name,
      description: row.description || '',
      template_id: row.template_id ?? null,
      script: row.script,
      host_ids: [...row.host_ids],
      timeout_seconds: row.timeout_seconds,
      cron_preset: preset ? preset.value : 'custom',
      cron_expression: row.cron_expression,
      timezone: row.timezone,
      is_enabled: row.is_enabled,
    }
  } else {
    scheduleForm.value = {
      name: '',
      description: '',
      template_id: null,
      script: '',
      host_ids: [],
      timeout_seconds: 120,
      cron_preset: '0 2 * * *',
      cron_expression: '0 2 * * *',
      timezone: 'Asia/Shanghai',
      is_enabled: true,
    }
  }
  scheduleDialogVisible.value = true
}

async function saveSchedule() {
  if (!scheduleForm.value.name.trim()) {
    ElMessage.warning('请填写名称')
    return
  }
  if (!scheduleForm.value.host_ids.length) {
    ElMessage.warning('请选择目标主机')
    return
  }
  const script =
    scheduleForm.value.script.trim() ||
    templates.value.find((t) => t.id === scheduleForm.value.template_id)?.script?.trim()
  if (!script) {
    ElMessage.warning('请填写脚本或选择模板')
    return
  }
  if (!scheduleForm.value.cron_expression.trim()) {
    ElMessage.warning('请填写 Cron 表达式')
    return
  }
  const payload = {
    name: scheduleForm.value.name.trim(),
    description: scheduleForm.value.description.trim() || undefined,
    template_id: scheduleForm.value.template_id || undefined,
    script: scheduleForm.value.script.trim() || undefined,
    host_ids: scheduleForm.value.host_ids,
    timeout_seconds: scheduleForm.value.timeout_seconds,
    cron_expression: scheduleForm.value.cron_expression.trim(),
    timezone: scheduleForm.value.timezone.trim() || 'Asia/Shanghai',
    is_enabled: scheduleForm.value.is_enabled,
  }
  scheduleSaving.value = true
  try {
    if (editingSchedule.value) {
      await jobsApi.updateSchedule(editingSchedule.value.id, payload)
      ElMessage.success('定时作业已更新')
    } else {
      await jobsApi.createSchedule(payload)
      ElMessage.success('定时作业已创建')
    }
    scheduleDialogVisible.value = false
    await loadSchedules()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  } finally {
    scheduleSaving.value = false
  }
}

async function deleteSchedule(row: JobSchedule) {
  await ElMessageBox.confirm(`确定删除定时作业「${row.name}」？`, '确认')
  try {
    await jobsApi.deleteSchedule(row.id)
    ElMessage.success('已删除')
    await loadSchedules()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

async function toggleSchedule(row: JobSchedule, enabled: boolean) {
  try {
    await jobsApi.updateSchedule(row.id, { is_enabled: enabled })
    ElMessage.success(enabled ? '已启用' : '已停用')
    await loadSchedules()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '操作失败')
  }
}

async function runScheduleNow(row: JobSchedule) {
  try {
    await jobsApi.runScheduleNow(row.id)
    ElMessage.success('已触发执行')
    await Promise.all([loadSchedules(), loadRuns()])
    activeTab.value = 'runs'
    startPolling()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '执行失败')
  }
}

async function openRunDetail(run: JobRun) {
  const { data } = await jobsApi.getRun(run.id)
  detailRun.value = data
  detailVisible.value = true
}

function formatDateTime(value?: string) {
  return formatLocalDateTime(value)
}

function statusTagType(status: string) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'partial' || status === 'skipped') return 'warning'
  if (status === 'running' || status === 'queued') return 'primary'
  return 'info'
}

function hasActiveRuns() {
  return runs.value.some((r) => ['pending', 'queued', 'running'].includes(r.status))
}

function startPolling() {
  if (pollTimer) return
  pollTimer = setInterval(async () => {
    if (!hasActiveRuns()) {
      stopPolling()
      return
    }
    await loadRuns()
  }, 2000)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

onMounted(async () => {
  await loadAll()
  if (hasActiveRuns()) startPolling()
})

onUnmounted(stopPolling)
</script>

<template>
  <el-card>
    <el-tabs v-model="activeTab">
      <el-tab-pane label="任务列表" name="tasks">
        <div style="margin-bottom: 12px">
          <el-button v-if="canExecute" type="primary" @click="openScheduleDialog()">新建定时作业</el-button>
        </div>
        <el-table :data="schedules" stripe>
          <el-table-column prop="name" label="名称" min-width="140" />
          <el-table-column prop="cron_expression" label="Cron" width="120" />
          <el-table-column prop="timezone" label="时区" width="130" />
          <el-table-column label="主机数" width="80">
            <template #default="{ row }">{{ row.host_ids?.length || 0 }}</template>
          </el-table-column>
          <el-table-column label="下次执行" width="170">
            <template #default="{ row }">{{ formatDateTime(row.next_run_at) }}</template>
          </el-table-column>
          <el-table-column label="上次执行" width="170">
            <template #default="{ row }">{{ formatDateTime(row.last_run_at) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag v-if="row.last_run_status" :type="statusTagType(row.last_run_status)" size="small">
                {{ row.last_run_status }}
              </el-tag>
              <span v-else class="hint">-</span>
            </template>
          </el-table-column>
          <el-table-column label="启用" width="80">
            <template #default="{ row }">
              <el-switch
                v-if="canExecute"
                :model-value="row.is_enabled"
                @change="(v: boolean) => toggleSchedule(row, v)"
              />
              <el-tag v-else :type="row.is_enabled ? 'success' : 'info'" size="small">
                {{ row.is_enabled ? '是' : '否' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <el-button v-if="canExecute" link type="primary" @click="openScheduleDialog(row)">编辑</el-button>
              <el-button v-if="canExecute" link type="success" @click="runScheduleNow(row)">立即执行</el-button>
              <el-button v-if="canExecute" link type="danger" @click="deleteSchedule(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-if="!schedules.length" description="暂无定时作业" />
        <p class="hint schedule-hint">Cron 格式：分 时 日 月 周（如 0 2 * * * 表示每天 02:00）</p>
      </el-tab-pane>

      <el-tab-pane label="执行记录" name="runs">
        <el-table :data="runs" stripe>
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column label="定时任务" min-width="120">
            <template #default="{ row }">
              {{ row.schedule_id ? scheduleNameById.get(row.schedule_id) || `#${row.schedule_id}` : '-' }}
            </template>
          </el-table-column>
          <el-table-column prop="name" label="作业名称" min-width="140" />
          <el-table-column label="主机数" width="80">
            <template #default="{ row }">{{ row.host_ids?.length || 0 }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="created_at" label="执行时间" width="180">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="100">
            <template #default="{ row }">
              <el-button link type="primary" @click="openRunDetail(row)">详情</el-button>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-if="!runs.length" description="暂无定时执行记录" />
      </el-tab-pane>
    </el-tabs>
  </el-card>

  <el-dialog
    v-model="scheduleDialogVisible"
    :title="editingSchedule ? '编辑定时作业' : '新建定时作业'"
    width="720px"
  >
    <el-form label-width="100px">
      <el-form-item label="名称" required>
        <el-input v-model="scheduleForm.name" />
      </el-form-item>
      <el-form-item label="说明">
        <el-input v-model="scheduleForm.description" />
      </el-form-item>
      <el-form-item label="脚本模板">
        <el-select
          v-model="scheduleForm.template_id"
          clearable
          placeholder="可选"
          style="width: 100%"
          @change="onScheduleTemplateSelect"
        >
          <el-option v-for="t in templates" :key="t.id" :label="t.name" :value="t.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="脚本内容" required>
        <el-input v-model="scheduleForm.script" type="textarea" :rows="6" />
      </el-form-item>
      <el-form-item label="目标主机" required>
        <el-select v-model="scheduleForm.host_ids" multiple filterable style="width: 100%">
          <el-option
            v-for="h in hosts"
            :key="h.id"
            :label="`${h.name} (${h.hostname}:${h.port})`"
            :value="h.id"
            :disabled="!h.has_credential"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="超时(秒)">
        <el-input-number v-model="scheduleForm.timeout_seconds" :min="10" :max="3600" />
      </el-form-item>
      <el-form-item label="调度周期" required>
        <div class="cron-row">
          <el-select v-model="scheduleForm.cron_preset" style="width: 180px" @change="onScheduleCronPresetChange">
            <el-option v-for="p in CRON_PRESETS" :key="p.value" :label="p.label" :value="p.value" />
            <el-option label="自定义" value="custom" />
          </el-select>
          <el-input
            v-model="scheduleForm.cron_expression"
            placeholder="0 2 * * *"
            :disabled="scheduleForm.cron_preset !== 'custom'"
          />
        </div>
      </el-form-item>
      <el-form-item label="时区">
        <el-input v-model="scheduleForm.timezone" placeholder="Asia/Shanghai" />
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="scheduleForm.is_enabled" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="scheduleDialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="scheduleSaving" @click="saveSchedule">保存</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="detailVisible" title="执行详情" size="60%">
    <template v-if="detailRun">
      <el-descriptions :column="2" border>
        <el-descriptions-item label="名称">{{ detailRun.name }}</el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag :type="statusTagType(detailRun.status)" size="small">{{ detailRun.status }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="超时">{{ detailRun.timeout_seconds }}s</el-descriptions-item>
        <el-descriptions-item label="完成时间">{{ detailRun.finished_at || '-' }}</el-descriptions-item>
      </el-descriptions>
      <el-divider />
      <div class="script-block">
        <div class="block-title">执行脚本</div>
        <pre>{{ detailRun.script }}</pre>
      </div>
      <el-divider />
      <el-table :data="detailRun.results || []" stripe>
        <el-table-column prop="host_name" label="主机" width="120" />
        <el-table-column prop="hostname" label="地址" width="140" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="exit_code" label="退出码" width="80" />
        <el-table-column label="输出">
          <template #default="{ row }">
            <pre class="output-pre">{{ row.output || '-' }}</pre>
          </template>
        </el-table-column>
      </el-table>
    </template>
  </el-drawer>
</template>

<style scoped>
.hint { font-size: 12px; color: #909399; margin-top: 4px; }
.schedule-hint { margin-top: 12px; }
.cron-row {
  display: flex;
  gap: 10px;
  width: 100%;
}
.cron-row .el-input { flex: 1; }
.script-block pre,
.output-pre {
  margin: 0;
  padding: 8px;
  background: #1e1e1e;
  color: #d4d4d4;
  border-radius: 4px;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 200px;
  overflow: auto;
}
.block-title { font-weight: 600; margin-bottom: 8px; }
</style>
