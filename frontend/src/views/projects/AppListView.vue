<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { projectApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useProjectStore } from '@/stores/project'

const auth = useAuthStore()
const projectStore = useProjectStore()

const canManageApp = computed(() => auth.hasPermission('app:manage'))

const apps = ref<any[]>([])
const allProjects = ref<any[]>([])

const appForm = ref({ name: '', description: '', approval_required: false })
const appDialogVisible = ref(false)
const editingApp = ref<any>(null)
const appDialogForm = ref({ name: '', description: '', approval_required: false })

const copyDialogVisible = ref(false)
const copySourceApp = ref<any>(null)
const copyTargetIds = ref<number[]>([])
const copying = ref(false)

const currentProject = computed(() =>
  projectStore.projects.find((p) => p.id === projectStore.currentProjectId) || null,
)

const copyTargetOptions = computed(() =>
  allProjects.value.filter((d) => d.is_active && d.id !== projectStore.currentProjectId),
)

async function loadProjects() {
  const { data } = await projectApi.list()
  allProjects.value = data
}

async function loadApps() {
  if (!projectStore.currentProjectId) {
    apps.value = []
    return
  }
  const { data } = await projectApi.appsWithEnvs(projectStore.currentProjectId)
  apps.value = data
}

async function createApp() {
  if (!projectStore.currentProjectId) {
    ElMessage.warning('请先选择项目')
    return
  }
  if (!appForm.value.name.trim()) {
    ElMessage.warning('请填写应用名称')
    return
  }
  await projectApi.createApp(projectStore.currentProjectId, appForm.value)
  ElMessage.success('应用创建成功')
  appForm.value = { name: '', description: '', approval_required: false }
  await loadApps()
}

function openAppDialog(app: any) {
  editingApp.value = app
  appDialogForm.value = {
    name: app.name,
    description: app.description || '',
    approval_required: !!app.approval_required,
  }
  appDialogVisible.value = true
}

async function saveApp() {
  if (!projectStore.currentProjectId || !editingApp.value) return
  if (!appDialogForm.value.name.trim()) {
    ElMessage.warning('请填写应用名称')
    return
  }
  await projectApi.updateApp(projectStore.currentProjectId, editingApp.value.id, appDialogForm.value)
  ElMessage.success('应用已更新')
  appDialogVisible.value = false
  await loadApps()
}

async function deleteApp(app: any) {
  if (!projectStore.currentProjectId) return
  await ElMessageBox.confirm(`确定删除应用「${app.name}」及其任务配置？`, '确认', { type: 'warning' })
  await projectApi.deleteApp(projectStore.currentProjectId, app.id)
  ElMessage.success('应用已删除')
  await loadApps()
}

function openCopyDialog(app: any) {
  copySourceApp.value = app
  copyTargetIds.value = []
  copyDialogVisible.value = true
}

async function copyApp() {
  if (!projectStore.currentProjectId || !copySourceApp.value) return
  if (!copyTargetIds.value.length) {
    ElMessage.warning('请选择目标项目')
    return
  }
  copying.value = true
  try {
    const { data } = await projectApi.copyApp(projectStore.currentProjectId, copySourceApp.value.id, {
      target_project_ids: copyTargetIds.value,
    })
    const names = data.items.map((i) => `${i.project_name}→${i.app_name}`).join('、')
    ElMessage.success(`已复制到：${names}`)
    copyDialogVisible.value = false
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '复制失败')
  } finally {
    copying.value = false
  }
}

onMounted(async () => {
  await loadProjects()
  await projectStore.fetchProjects()
  await loadApps()
})

watch(() => projectStore.currentProjectId, loadApps)
</script>

<template>
  <el-card>
    <template #header>
      <div class="card-header">
        <span>应用列表</span>
        <el-button v-if="canManageApp && projectStore.currentProjectId" link type="primary" @click="$router.push('/projects/envs')">
          任务配置 →
        </el-button>
      </div>
    </template>

    <template v-if="projectStore.currentProjectId">
      <el-table :data="apps" stripe row-key="id">
        <el-table-column prop="name" label="应用名" />
        <el-table-column prop="description" label="描述" />
        <el-table-column label="发布审批" width="100">
          <template #default="{ row }">
            <el-tag :type="row.approval_required ? 'warning' : 'info'" size="small">
              {{ row.approval_required ? '已启用' : '未启用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="任务数" width="80">
          <template #default="{ row }">{{ row.envs?.length || 0 }}</template>
        </el-table-column>
        <el-table-column v-if="canManageApp" label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openAppDialog(row)">编辑</el-button>
            <el-button link type="primary" @click="openCopyDialog(row)">复制</el-button>
            <el-button link type="danger" @click="deleteApp(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <template v-if="canManageApp">
        <el-divider />
        <el-form :inline="true" :model="appForm">
          <el-form-item label="应用名"><el-input v-model="appForm.name" placeholder="应用名称" /></el-form-item>
          <el-form-item label="描述"><el-input v-model="appForm.description" placeholder="可选" /></el-form-item>
          <el-form-item label="发布审批">
            <el-switch v-model="appForm.approval_required" active-text="启用" inactive-text="关闭" />
          </el-form-item>
          <el-form-item><el-button type="primary" @click="createApp">创建应用</el-button></el-form-item>
        </el-form>
      </template>
    </template>
    <el-empty v-else description="请先在上方选择项目，或在「全局配置 → 项目配置」中创建项目" />
  </el-card>

  <el-dialog v-model="appDialogVisible" title="编辑应用" width="460px">
    <el-form label-width="80px">
      <el-form-item label="应用名" required>
        <el-input v-model="appDialogForm.name" />
      </el-form-item>
      <el-form-item label="描述">
        <el-input v-model="appDialogForm.description" />
      </el-form-item>
      <el-form-item label="发布审批">
        <el-switch v-model="appDialogForm.approval_required" active-text="启用" inactive-text="关闭" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="appDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveApp">保存</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="copyDialogVisible" title="复制应用到其他项目" width="480px">
    <p v-if="copySourceApp" class="copy-hint">
      将复制应用「<strong>{{ copySourceApp.name }}</strong>」及其全部任务配置（含镜像、端口、主机绑定）。
    </p>
    <el-form label-width="90px">
      <el-form-item label="目标项目" required>
        <el-select v-model="copyTargetIds" multiple filterable placeholder="选择一个或多个项目" style="width: 100%">
          <el-option v-for="d in copyTargetOptions" :key="d.id" :label="d.name" :value="d.id" />
        </el-select>
        <div v-if="!copyTargetOptions.length" class="form-hint">没有其他可用项目</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="copyDialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="copying" :disabled="!copyTargetIds.length" @click="copyApp">
        确认复制
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.form-hint {
  font-size: 12px;
  color: var(--op-text-muted);
  margin-top: 6px;
}
.copy-hint {
  margin: 0 0 16px;
  font-size: 14px;
  color: var(--el-text-color-regular);
}
</style>
