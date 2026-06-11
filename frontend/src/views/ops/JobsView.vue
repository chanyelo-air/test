<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  jobsApi,
  type JobHost,
  type JobMarketplaceCategory,
  type JobMarketplaceTemplate,
  type JobRun,
  type JobTemplate,
} from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const activeTab = ref('execute')
const hosts = ref<JobHost[]>([])
const templates = ref<JobTemplate[]>([])
const runs = ref<JobRun[]>([])
const executing = ref(false)
const detailVisible = ref(false)
const detailRun = ref<JobRun | null>(null)
const templateDialogVisible = ref(false)
const editingTemplate = ref<JobTemplate | null>(null)
const marketCategory = ref('')
const marketKeyword = ref('')
const marketLoading = ref(false)
const marketCategories = ref<JobMarketplaceCategory[]>([])
const marketTemplates = ref<JobMarketplaceTemplate[]>([])
const marketPreviewVisible = ref(false)
const marketPreview = ref<JobMarketplaceTemplate | null>(null)
const importingKey = ref('')

const executeForm = ref({
  name: '',
  template_id: null as number | null,
  script: '',
  host_ids: [] as number[],
  timeout_seconds: 120,
})

const templateForm = ref({
  name: '',
  script: '',
  description: '',
  timeout_seconds: 120,
})

const selectedTemplate = computed(() =>
  templates.value.find((t) => t.id === executeForm.value.template_id),
)

let pollTimer: ReturnType<typeof setInterval> | null = null

async function loadHosts() {
  const { data } = await jobsApi.hosts()
  hosts.value = data
}

async function loadTemplates() {
  const { data } = await jobsApi.templates()
  templates.value = data
}

async function loadMarketCategories() {
  try {
    const { data } = await jobsApi.marketplaceCategories()
    marketCategories.value = data
  } catch {
    marketCategories.value = []
  }
}

async function loadMarketplace() {
  marketLoading.value = true
  try {
    const { data } = await jobsApi.marketplaceTemplates({
      category: marketCategory.value || undefined,
      q: marketKeyword.value.trim() || undefined,
    })
    marketTemplates.value = data
  } catch (e: any) {
    marketTemplates.value = []
    ElMessage.error(e?.response?.data?.detail || '加载模板市场失败，请确认后端已更新并重启')
  } finally {
    marketLoading.value = false
  }
}

function openMarketPreview(item: JobMarketplaceTemplate) {
  marketPreview.value = item
  marketPreviewVisible.value = true
}

async function importMarketTemplate(item: JobMarketplaceTemplate, goExecute = false) {
  importingKey.value = item.key
  try {
    const { data } = await jobsApi.importMarketplaceTemplate(item.key)
    ElMessage.success(`已导入模板「${data.name}」`)
    await loadTemplates()
    if (goExecute) {
      activeTab.value = 'execute'
      executeForm.value.template_id = data.id
      onTemplateSelect(data.id)
    } else {
      activeTab.value = 'templates'
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '导入失败')
  } finally {
    importingKey.value = ''
  }
}

async function loadRuns() {
  const { data } = await jobsApi.runs()
  runs.value = data
}

async function loadAll() {
  await Promise.all([loadHosts(), loadTemplates(), loadRuns()])
}

function onTemplateSelect(id: number | null) {
  executeForm.value.template_id = id
  const tpl = templates.value.find((t) => t.id === id)
  if (tpl) {
    executeForm.value.script = tpl.script
    executeForm.value.timeout_seconds = tpl.timeout_seconds
    if (!executeForm.value.name) executeForm.value.name = tpl.name
  }
}

async function executeJob() {
  if (!executeForm.value.host_ids.length) {
    ElMessage.warning('请选择目标主机')
    return
  }
  const script = executeForm.value.script.trim() || selectedTemplate.value?.script?.trim()
  if (!script) {
    ElMessage.warning('请填写脚本或选择模板')
    return
  }
  executing.value = true
  try {
    await jobsApi.trigger({
      name: executeForm.value.name || undefined,
      template_id: executeForm.value.template_id || undefined,
      script: executeForm.value.script.trim() || undefined,
      host_ids: executeForm.value.host_ids,
      timeout_seconds: executeForm.value.timeout_seconds,
    })
    ElMessage.success('作业已提交')
    activeTab.value = 'runs'
    await loadRuns()
    startPolling()
  } finally {
    executing.value = false
  }
}

function openTemplateDialog(tpl?: JobTemplate) {
  editingTemplate.value = tpl || null
  templateForm.value = tpl
    ? {
        name: tpl.name,
        script: tpl.script,
        description: tpl.description || '',
        timeout_seconds: tpl.timeout_seconds,
      }
    : { name: '', script: '', description: '', timeout_seconds: 120 }
  templateDialogVisible.value = true
}

async function saveTemplate() {
  if (!templateForm.value.name.trim() || !templateForm.value.script.trim()) {
    ElMessage.warning('请填写模板名称和脚本')
    return
  }
  if (editingTemplate.value) {
    await jobsApi.updateTemplate(editingTemplate.value.id, templateForm.value)
    ElMessage.success('模板已更新')
  } else {
    await jobsApi.createTemplate(templateForm.value)
    ElMessage.success('模板已创建')
  }
  templateDialogVisible.value = false
  await loadTemplates()
}

async function deleteTemplate(tpl: JobTemplate) {
  await ElMessageBox.confirm(`确定删除模板「${tpl.name}」？`, '确认')
  await jobsApi.deleteTemplate(tpl.id)
  ElMessage.success('已删除')
  await loadTemplates()
}

async function openRunDetail(run: JobRun) {
  const { data } = await jobsApi.getRun(run.id)
  detailRun.value = data
  detailVisible.value = true
}

function statusTagType(status: string) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'partial') return 'warning'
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
  await loadMarketCategories()
  await loadMarketplace()
  if (hasActiveRuns()) startPolling()
})

onUnmounted(stopPolling)
</script>

<template>
  <el-card>
    <el-tabs v-model="activeTab">
      <el-tab-pane label="执行作业" name="execute">
        <el-form label-width="90px" style="max-width: 900px">
          <el-form-item label="作业名称">
            <el-input v-model="executeForm.name" placeholder="可选，默认自动生成" />
          </el-form-item>
          <el-form-item label="脚本模板">
            <el-select
              v-model="executeForm.template_id"
              clearable
              placeholder="可选，从模板加载脚本"
              style="width: 100%"
              @change="onTemplateSelect"
            >
              <el-option v-for="t in templates" :key="t.id" :label="t.name" :value="t.id" />
            </el-select>
          </el-form-item>
          <el-form-item label="脚本内容" required>
            <el-input
              v-model="executeForm.script"
              type="textarea"
              :rows="8"
              placeholder="bash 命令，如: uptime && df -h"
            />
          </el-form-item>
          <el-form-item label="超时(秒)">
            <el-input-number v-model="executeForm.timeout_seconds" :min="10" :max="3600" />
          </el-form-item>
          <el-form-item label="目标主机" required>
            <el-select
              v-model="executeForm.host_ids"
              multiple
              filterable
              placeholder="选择有 execute_script 授权的主机"
              style="width: 100%"
            >
              <el-option
                v-for="h in hosts"
                :key="h.id"
                :label="`${h.name} (${h.hostname}:${h.port})`"
                :value="h.id"
                :disabled="!h.has_credential"
              />
            </el-select>
            <div v-if="!hosts.length" class="hint">暂无可执行主机，请在资产授权中授予 execute_script</div>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="executing" @click="executeJob">并发执行</el-button>
          </el-form-item>
        </el-form>
      </el-tab-pane>

      <el-tab-pane label="模板市场" name="market">
        <div class="market-toolbar">
          <el-select v-model="marketCategory" clearable placeholder="全部分类" style="width: 140px" @change="loadMarketplace">
            <el-option
              v-for="cat in marketCategories"
              :key="cat.key"
              :label="cat.label"
              :value="cat.key"
            />
          </el-select>
          <el-input
            v-model="marketKeyword"
            clearable
            placeholder="搜索名称 / 说明 / 标签"
            style="width: 260px"
            @keyup.enter="loadMarketplace"
            @clear="loadMarketplace"
          />
          <el-button @click="loadMarketplace">搜索</el-button>
        </div>
        <div v-loading="marketLoading" class="market-grid">
          <el-card v-for="item in marketTemplates" :key="item.key" shadow="hover" class="market-card">
            <div class="market-card-head">
              <div class="market-title">{{ item.name }}</div>
              <el-tag size="small" type="info">{{ item.category_label }}</el-tag>
            </div>
            <p class="market-desc">{{ item.description }}</p>
            <div class="market-tags">
              <el-tag v-for="tag in item.tags" :key="tag" size="small" effect="plain">{{ tag }}</el-tag>
              <el-tag size="small" effect="plain">{{ item.timeout_seconds }}s</el-tag>
            </div>
            <div class="market-actions">
              <el-button link type="primary" @click="openMarketPreview(item)">预览脚本</el-button>
              <el-button
                type="primary"
                plain
                :loading="importingKey === item.key"
                @click="importMarketTemplate(item)"
              >
                导入到项目
              </el-button>
              <el-button
                type="success"
                :loading="importingKey === item.key"
                @click="importMarketTemplate(item, true)"
              >
                导入并执行
              </el-button>
            </div>
          </el-card>
        </div>
        <el-empty v-if="!marketLoading && !marketTemplates.length" description="暂无匹配模板" />
      </el-tab-pane>

      <el-tab-pane label="脚本模板" name="templates">
        <div style="margin-bottom: 12px">
          <el-button type="primary" @click="openTemplateDialog()">新建模板</el-button>
        </div>
        <el-table :data="templates" stripe>
          <el-table-column prop="name" label="名称" />
          <el-table-column prop="description" label="说明" />
          <el-table-column prop="timeout_seconds" label="超时(秒)" width="100" />
          <el-table-column label="操作" width="160">
            <template #default="{ row }">
              <el-button link type="primary" @click="openTemplateDialog(row)">编辑</el-button>
              <el-button link type="danger" @click="deleteTemplate(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <el-tab-pane label="执行记录" name="runs">
        <el-table :data="runs" stripe>
          <el-table-column prop="id" label="ID" width="70" />
          <el-table-column prop="name" label="名称" />
          <el-table-column label="主机数" width="80">
            <template #default="{ row }">{{ row.host_ids?.length || 0 }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)" size="small">{{ row.status }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="创建时间" width="180">
            <template #default="{ row }">{{ formatLocalDateTime(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="100">
            <template #default="{ row }">
              <el-button link type="primary" @click="openRunDetail(row)">详情</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>
  </el-card>

  <el-dialog v-model="templateDialogVisible" :title="editingTemplate ? '编辑模板' : '新建模板'" width="640px">
    <el-form label-width="90px">
      <el-form-item label="名称" required>
        <el-input v-model="templateForm.name" />
      </el-form-item>
      <el-form-item label="说明">
        <el-input v-model="templateForm.description" />
      </el-form-item>
      <el-form-item label="超时(秒)">
        <el-input-number v-model="templateForm.timeout_seconds" :min="10" :max="3600" />
      </el-form-item>
      <el-form-item label="脚本" required>
        <el-input v-model="templateForm.script" type="textarea" :rows="10" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="templateDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveTemplate">保存</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="marketPreviewVisible" :title="marketPreview?.name || '脚本预览'" width="720px">
    <p v-if="marketPreview" class="market-preview-desc">{{ marketPreview.description }}</p>
    <pre v-if="marketPreview" class="preview-pre">{{ marketPreview.script }}</pre>
    <template #footer>
      <el-button @click="marketPreviewVisible = false">关闭</el-button>
      <el-button
        v-if="marketPreview"
        type="primary"
        :loading="importingKey === marketPreview.key"
        @click="importMarketTemplate(marketPreview); marketPreviewVisible = false"
      >
        导入到项目
      </el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="detailVisible" title="作业详情" size="60%">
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
.market-toolbar {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 16px;
}
.market-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 14px;
}
.market-card :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-height: 180px;
}
.market-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 8px;
}
.market-title {
  font-size: 15px;
  font-weight: 600;
}
.market-desc {
  margin: 0;
  font-size: 13px;
  color: #606266;
  line-height: 1.5;
  flex: 1;
}
.market-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.market-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.market-preview-desc {
  margin: 0 0 12px;
  color: #606266;
  font-size: 13px;
}
.preview-pre {
  margin: 0;
  padding: 12px;
  background: #1e1e1e;
  color: #d4d4d4;
  border-radius: 4px;
  font-size: 12px;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 420px;
  overflow: auto;
}
</style>
