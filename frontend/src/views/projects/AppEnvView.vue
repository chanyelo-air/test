<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cmdbApi, projectApi, registryApi, type ImageRegistry } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useEnvDefinitionsStore } from '@/stores/envDefinitions'
import { useProjectStore } from '@/stores/project'

const auth = useAuthStore()
const projectStore = useProjectStore()
const envDefinitions = useEnvDefinitionsStore()

const canManageApp = computed(() => auth.hasPermission('app:manage'))

const PROVIDER_LABELS: Record<string, string> = {
  harbor: 'Harbor',
  aliyun: '阿里云',
  tencent: '腾讯云',
}

const apps = ref<any[]>([])
const allHosts = ref<any[]>([])
const cmdbTree = ref<any[]>([])
const registries = ref<ImageRegistry[]>([])
const gitRegistries = ref<Array<{ id: number; name: string }>>([])
const loading = ref(false)
const saving = ref(false)
const deleting = ref(false)
const copying = ref(false)

const copyDialogVisible = ref(false)
const copySource = ref<any>(null)
const copyTargetIds = ref<number[]>([])
const allProjects = ref<any[]>([])

const copyTargetOptions = computed(() =>
  allProjects.value.filter((d) => d.is_active && d.id !== projectStore.currentProjectId),
)

const selectedAppId = ref<number | null>(null)
const selectedEnvId = ref<number | null>(null)
const isNewEnv = ref(false)

const envForm = ref({
  deploy_type: 'docker' as 'docker' | 'git',
  registry_id: null as number | null,
  env_name: 'dev',
  image_repo: '',
  git_repo_url: '',
  git_registry_id: null as number | null,
  git_ref_mode: 'both' as 'tag' | 'branch' | 'both',
  git_ref_filter: '',
  image_tag_filter: '',
  build_container_image: '',
  build_script: '',
  publish_target: 'remote' as 'local' | 'remote',
  approval_required: false,
  port_mappings: '',
  network_mode: 'bridge',
  container_args: '',
  host_ids: [] as number[],
  node_ids: [] as number[],
})

const isGitDeploy = computed(() => envForm.value.deploy_type === 'git')
const isLocalPublish = computed(() => isGitDeploy.value && envForm.value.publish_target === 'local')
const isRemotePublish = computed(() => !isGitDeploy.value || envForm.value.publish_target === 'remote')

const selectedApp = computed(() => apps.value.find((a) => a.id === selectedAppId.value) || null)

const envsInApp = computed(() => selectedApp.value?.envs || [])

const appSelectOptions = computed(() =>
  apps.value.map((app) => ({
    value: app.id,
    label: app.name,
    envCount: app.envs?.length || 0,
  })),
)

const envNameOptions = computed(() => {
  const currentId = editingEnv.value?.id
  const used = new Set(
    envsInApp.value
      .filter((env: any) => env.id !== currentId)
      .map((env: any) => env.env_name),
  )
  return envDefinitions.items.filter((item) => !used.has(item.code))
})

function availableEnvCode() {
  const used = new Set(envsInApp.value.map((env: any) => env.env_name))
  return envDefinitions.items.find((item) => !used.has(item.code))?.code || defaultEnvCode()
}

function envDisplayName(name: string) {
  return envDefinitions.displayName(name)
}

function defaultEnvCode() {
  return envDefinitions.items[0]?.code || 'dev'
}

const editingEnv = computed(() => {
  if (!selectedEnvId.value || isNewEnv.value) return null
  return envsInApp.value.find((e: any) => e.id === selectedEnvId.value) || null
})

const showForm = computed(() => !!selectedAppId.value && (isNewEnv.value || !!selectedEnvId.value))

function deployTypeLabel(type?: string) {
  if (type === 'git') return 'Git'
  return 'Docker'
}

function deployTypeTag(type?: string) {
  if (type === 'git') return 'success'
  return 'info'
}

function defaultEnvForm() {
  return {
    deploy_type: 'docker' as 'docker' | 'git',
    registry_id: registries.value[0]?.id ?? null,
    env_name: defaultEnvCode(),
    image_repo: '',
    git_repo_url: '',
    git_registry_id: null as number | null,
    git_ref_mode: 'both' as 'tag' | 'branch' | 'both',
    git_ref_filter: '',
    image_tag_filter: '',
    build_container_image: '',
    build_script:
      '#编译\ndotnet publish -c Release -o ./publish\n#发布\ndocker build -t myapp:{image_tag} .\ndocker run -d --name myapp myapp:{image_tag}',
    publish_target: 'remote' as 'local' | 'remote',
    approval_required: false,
    port_mappings: '8080:8080',
    network_mode: 'bridge',
    container_args: '',
    host_ids: [] as number[],
    node_ids: [] as number[],
  }
}

function loadEnvToForm(env: any) {
  envForm.value = {
    deploy_type: env.deploy_type === 'git' ? 'git' : 'docker',
    registry_id: env.registry_id ?? registries.value[0]?.id ?? null,
    env_name: env.env_name,
    image_repo: env.image_repo || '',
    git_repo_url: env.git_repo_url || '',
    git_registry_id: env.git_registry_id ?? null,
    git_ref_mode: env.git_ref_mode || 'both',
    git_ref_filter: env.git_ref_filter || '',
    image_tag_filter: env.image_tag_filter || '',
    build_container_image: env.build_container_image || '',
    build_script: env.build_script || '',
    publish_target: env.publish_target === 'local' ? 'local' : 'remote',
    approval_required: !!env.approval_required,
    port_mappings: env.port_mappings || (env.container_port ? `${env.container_port}:${env.container_port}` : ''),
    network_mode: env.network_mode || 'bridge',
    container_args: env.container_args || '',
    host_ids: env.publish_target === 'local' ? [] : [...(env.host_ids || [])],
    node_ids: env.publish_target === 'local' ? [] : [...(env.node_ids || [])].map((id) => Number(id)),
  }
}

async function loadGitRegistries() {
  try {
    const { data } = await registryApi.list()
    gitRegistries.value = data.filter((r) => r.provider === 'git').map((r) => ({ id: r.id, name: r.name }))
  } catch {
    gitRegistries.value = []
  }
}

async function loadRegistries() {
  const { data } = await registryApi.list()
  registries.value = data.filter((r) => r.is_active && r.provider !== 'git')
}

async function loadCmdbTree() {
  const { data } = await cmdbApi.tree()
  cmdbTree.value = data
}

async function loadApps() {
  if (!projectStore.currentProjectId) {
    apps.value = []
    selectedAppId.value = null
    selectedEnvId.value = null
    isNewEnv.value = false
    return
  }
  loading.value = true
  try {
    const { data } = await projectApi.appsWithEnvs(projectStore.currentProjectId)
    apps.value = data
    syncSelectionAfterLoad()
  } catch (e: any) {
    apps.value = []
    ElMessage.error(e.response?.data?.detail || '加载任务配置失败')
  } finally {
    loading.value = false
  }
  try {
    const { data } = await cmdbApi.allHosts()
    allHosts.value = data
  } catch {
    allHosts.value = []
  }
}

function syncSelectionAfterLoad() {
  if (!apps.value.length) {
    selectedAppId.value = null
    selectedEnvId.value = null
    isNewEnv.value = false
    return
  }
  if (!selectedAppId.value || !apps.value.some((a) => a.id === selectedAppId.value)) {
    selectedAppId.value = apps.value[0]?.id ?? null
    selectedEnvId.value = null
    isNewEnv.value = false
    return
  }
  if (isNewEnv.value) return
  if (selectedEnvId.value && !envsInApp.value.some((e: any) => e.id === selectedEnvId.value)) {
    selectedEnvId.value = null
  }
  if (selectedEnvId.value) {
    const env = envsInApp.value.find((e: any) => e.id === selectedEnvId.value)
    if (env) loadEnvToForm(env)
  }
}

function onAppChange(appId: number | null) {
  if (!appId) {
    selectedAppId.value = null
    selectedEnvId.value = null
    isNewEnv.value = false
    return
  }
  selectedAppId.value = appId
  selectedEnvId.value = null
  isNewEnv.value = false
}

function openCopyDialog(env: any) {
  if (!selectedAppId.value || !selectedApp.value) return
  if (!copyTargetOptions.value.length) {
    ElMessage.warning('没有其他可用项目')
    return
  }
  copySource.value = env
  copyTargetIds.value = []
  copyDialogVisible.value = true
}

async function confirmCopyEnv() {
  if (!projectStore.currentProjectId || !selectedAppId.value || !copySource.value) return
  if (!copyTargetIds.value.length) {
    ElMessage.warning('请选择目标项目')
    return
  }
  copying.value = true
  try {
    const { data } = await projectApi.copyEnv(
      projectStore.currentProjectId,
      selectedAppId.value,
      copySource.value.id,
      { target_project_ids: copyTargetIds.value },
    )
    const names = data.items
      .map((i) => `${i.project_name}→${i.app_name}/${i.env_name}`)
      .join('、')
    ElMessage.success(`已复制到：${names}`)
    copyDialogVisible.value = false
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '复制失败')
  } finally {
    copying.value = false
  }
}

function editEnv(env: any) {
  isNewEnv.value = false
  selectedEnvId.value = env.id
  loadEnvToForm(env)
}

function cancelEdit() {
  selectedEnvId.value = null
  isNewEnv.value = false
}

function startNewEnv() {
  if (!selectedAppId.value) {
    ElMessage.warning('请先选择应用')
    return
  }
  if (!envNameOptions.value.length) {
    ElMessage.warning('该应用已配置全部任务，或请先在全局配置中添加环境配置')
    return
  }
  isNewEnv.value = true
  selectedEnvId.value = null
  envForm.value = { ...defaultEnvForm(), env_name: availableEnvCode() }
}

async function searchImageRepos(query: string, cb: (items: Array<{ value: string; registry_id?: number }>) => void) {
  const q = query.trim()
  if (!q) {
    cb([])
    return
  }
  if (!envForm.value.registry_id) {
    ElMessage.warning('请先选择镜像仓库源')
    cb([])
    return
  }
  try {
    const { data } = await registryApi.searchRepos(q, envForm.value.registry_id ?? undefined)
    const items = data.repositories.map((r) => ({
      value: r.image_repo,
      registry_id: r.registry_id,
    }))
    if (!items.length) {
      const reg = registries.value.find((r) => r.id === envForm.value.registry_id)
      if (reg?.namespace && !q.includes('/')) {
        items.push({
          value: `${reg.namespace}/${q}`,
          registry_id: reg.id,
        })
      }
    }
    cb(items)
  } catch (e: any) {
    ElMessage.warning(e.response?.data?.detail || '搜索镜像失败')
    cb([])
  }
}

function onRepoSelect(item: { value: string; registry_id?: number }) {
  if (item.registry_id) envForm.value.registry_id = item.registry_id
}

function formatEnvBindings(env: any) {
  const parts: string[] = []
  if (env.node_names?.length) parts.push(`目录: ${env.node_names.join('、')}`)
  if (env.host_names?.length) parts.push(`主机: ${env.host_names.join('、')}`)
  if (!parts.length && env.resolved_host_count) return `${env.resolved_host_count} 台`
  const summary = parts.join('；')
  if (env.resolved_host_count) return `${summary}（共 ${env.resolved_host_count} 台）`
  return summary || '-'
}

async function saveEnv() {
  if (!projectStore.currentProjectId || !selectedAppId.value) return
  if (isRemotePublish.value && !envForm.value.host_ids.length && !envForm.value.node_ids.length) {
    ElMessage.warning('远程发布请绑定 CMDB 子目录或宿主机')
    return
  }
  if (isGitDeploy.value) {
    if (!envForm.value.git_repo_url.trim()) {
      ElMessage.warning('请填写 Git 仓库地址')
      return
    }
    if (!envForm.value.build_script.trim()) {
      ElMessage.warning('请填写脚本')
      return
    }
  }
  if (isGitDeploy.value) {
    if (!envForm.value.git_repo_url.trim()) {
      ElMessage.warning('请填写 Git 仓库地址')
      return
    }
    if (!envForm.value.build_script.trim()) {
      ElMessage.warning('请填写脚本')
      return
    }
  }
  const payload = {
    ...envForm.value,
    host_ids: isLocalPublish.value ? [] : envForm.value.host_ids,
    node_ids: isLocalPublish.value ? [] : envForm.value.node_ids,
    ...(isGitDeploy.value
      ? {
          build_language: 'none',
          build_language_version: '',
          auto_install_runtime: false,
          git_workdir: null,
        }
      : {}),
  }
  saving.value = true
  try {
    if (editingEnv.value) {
      const { data } = await projectApi.updateEnv(
        projectStore.currentProjectId,
        selectedAppId.value,
        editingEnv.value.id,
        payload,
      )
      ElMessage.success('任务已更新')
      await loadApps()
      loadEnvToForm(data)
    } else {
      const { data } = await projectApi.createEnv(
        projectStore.currentProjectId,
        selectedAppId.value,
        payload,
      )
      ElMessage.success('任务配置已保存')
      isNewEnv.value = false
      await loadApps()
      selectedEnvId.value = data.id
      loadEnvToForm(data)
      return
    }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function removeEnv(env: any) {
  if (!projectStore.currentProjectId || !selectedAppId.value) return
  const label = `${envDisplayName(env.env_name)} (${env.env_name})`
  try {
    await ElMessageBox.confirm(
      `确定删除任务「${label}」？删除后该任务下的发布记录也将一并移除，且不可恢复。`,
      '确认删除',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deleting.value = true
  try {
    const { data } = await projectApi.deleteEnv(
      projectStore.currentProjectId,
      selectedAppId.value,
      env.id,
    )
    ElMessage.success(data.message || '已删除')
    if (selectedEnvId.value === env.id) {
      selectedEnvId.value = null
      isNewEnv.value = false
    }
    await loadApps()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  } finally {
    deleting.value = false
  }
}

onMounted(async () => {
  await Promise.all([loadRegistries(), loadCmdbTree(), loadGitRegistries(), envDefinitions.load()])
  await projectStore.fetchProjects()
  try {
    const { data } = await projectApi.list()
    allProjects.value = data
  } catch {
    allProjects.value = []
  }
  await loadApps()
})

watch(
  () => envForm.value.publish_target,
  (target) => {
    if (target === 'local') {
      envForm.value.host_ids = []
      envForm.value.node_ids = []
    }
  },
)

watch(() => projectStore.currentProjectId, () => {
  loadApps()
  loadGitRegistries()
})
</script>

<template>
  <div v-if="projectStore.currentProjectId" class="env-filters">
    <span class="filter-label">应用</span>
    <el-select
      :model-value="selectedAppId"
      placeholder="选择应用"
      style="width: 220px"
      :disabled="!appSelectOptions.length"
      clearable
      @change="onAppChange"
    >
      <el-option v-for="opt in appSelectOptions" :key="opt.value" :label="opt.label" :value="opt.value">
        <div class="select-option-row">
          <span>{{ opt.label }}</span>
          <span class="select-option-meta">{{ opt.envCount }} 个任务</span>
        </div>
      </el-option>
    </el-select>
  </div>

  <el-card v-loading="loading">
    <template v-if="!projectStore.currentProjectId">
      <el-empty description="请先在上方选择项目，或在「全局配置 → 项目配置」中创建项目" />
    </template>

    <template v-else-if="!apps.length">
      <el-empty description="暂无应用，请先在「应用列表」中创建应用">
        <el-button type="primary" @click="$router.push('/projects/apps')">去创建应用</el-button>
      </el-empty>
    </template>

    <template v-else-if="!selectedAppId">
      <el-empty description="请选择应用" />
    </template>

    <template v-else-if="!showForm">
      <div class="list-header">
        <h3 class="list-title">任务列表</h3>
        <el-button v-if="canManageApp" type="primary" :disabled="!selectedAppId" @click="startNewEnv">
          新建任务
        </el-button>
      </div>
      <el-empty v-if="!envsInApp.length" description="该应用暂无任务配置" />
      <el-table v-else :data="envsInApp" stripe>
        <el-table-column label="方式" width="90">
          <template #default="{ row }">
            <el-tag size="small" :type="deployTypeTag(row.deploy_type)">
              {{ deployTypeLabel(row.deploy_type) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="任务" width="140">
          <template #default="{ row }">
            {{ envDisplayName(row.env_name) }}
            <span class="env-code">({{ row.env_name }})</span>
          </template>
        </el-table-column>
        <el-table-column prop="registry_name" label="镜像仓库" width="120">
          <template #default="{ row }">
            <span v-if="row.deploy_type === 'git'">{{ row.git_repo_url || '-' }}</span>
            <span v-else>{{ row.registry_name || '-' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="镜像" min-width="140">
          <template #default="{ row }">
            <span v-if="row.deploy_type !== 'git'" class="mono">{{ row.image_repo || '-' }}</span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column label="绑定主机" min-width="180">
          <template #default="{ row }">
            <span v-if="row.deploy_type === 'git' && row.publish_target === 'local'">本机发布</span>
            <span v-else>{{ formatEnvBindings(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canManageApp" label="操作" width="168" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="editEnv(row)">编辑</el-button>
            <el-button link type="primary" @click="openCopyDialog(row)">复制</el-button>
            <el-button link type="danger" :loading="deleting" @click="removeEnv(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </template>

    <template v-else>
      <div class="form-header">
        <div>
          <h3 class="form-title">
            {{ isNewEnv ? '新建任务' : '编辑任务' }}
            <span v-if="selectedApp" class="form-target">· {{ selectedApp.name }}</span>
          </h3>
          <p v-if="editingEnv" class="form-sub">
            {{ envDisplayName(editingEnv.env_name) }} ({{ editingEnv.env_name }})
          </p>
        </div>
        <div class="form-header-actions">
          <el-tag v-if="isNewEnv" type="success" size="small">新建</el-tag>
          <el-button
            v-if="editingEnv && canManageApp"
            link
            type="primary"
            @click="openCopyDialog(editingEnv)"
          >
            复制
          </el-button>
          <el-button
            v-if="editingEnv && canManageApp"
            link
            type="danger"
            :loading="deleting"
            @click="removeEnv(editingEnv)"
          >
            删除
          </el-button>
          <el-button link @click="cancelEdit">返回列表</el-button>
        </div>
      </div>

      <el-form :model="envForm" label-width="110px" class="env-form">
        <el-form-item label="任务环境">
          <el-select v-model="envForm.env_name" :disabled="!canManageApp" style="width: 240px">
            <el-option
              v-for="opt in envNameOptions"
              :key="opt.code"
              :label="`${opt.label} (${opt.code})`"
              :value="opt.code"
            />
          </el-select>
          <div v-if="!envNameOptions.length" class="form-hint">
            请先在「系统管理 → 全局配置 → 环境配置」中添加环境
          </div>
        </el-form-item>
        <el-form-item label="发布方式">
          <el-radio-group v-model="envForm.deploy_type" :disabled="!canManageApp || !!editingEnv">
            <el-radio-button label="docker">Docker 镜像</el-radio-button>
            <el-radio-button label="git">Git 代码</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <template v-if="isGitDeploy">
          <el-form-item label="Git 仓库" required>
            <el-input
              v-model="envForm.git_repo_url"
              placeholder="https://github.com/org/repo.git"
              :disabled="!canManageApp"
            />
          </el-form-item>
          <el-form-item label="Git 凭证">
            <el-select
              v-model="envForm.git_registry_id"
              clearable
              placeholder="私有 HTTPS 仓库可选"
              style="width: 100%"
              :disabled="!canManageApp"
            >
              <el-option v-for="c in gitRegistries" :key="c.id" :label="c.name" :value="c.id" />
            </el-select>
            <p class="field-hint">在「密钥中心 → 仓库密钥」中添加 Git 类型凭证。</p>
          </el-form-item>
          <el-form-item label="镜像仓库">
            <el-select
              v-model="envForm.registry_id"
              clearable
              placeholder="推送/拉取镜像时选择"
              style="width: 100%"
              :disabled="!canManageApp"
            >
              <el-option
                v-for="r in registries"
                :key="r.id"
                :label="`${r.name} (${PROVIDER_LABELS[r.provider] || r.provider})`"
                :value="r.id"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="Tag / 分支">
            <el-radio-group v-model="envForm.git_ref_mode" :disabled="!canManageApp">
              <el-radio-button label="both">Tag + 分支</el-radio-button>
              <el-radio-button label="tag">仅 Tag</el-radio-button>
              <el-radio-button label="branch">仅分支</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="引用过滤">
            <el-input
              v-model="envForm.git_ref_filter"
              placeholder="可选，如 v*,release-* 多个用逗号分隔"
              :disabled="!canManageApp"
            />
            <p class="field-hint">发布流水线中仅展示匹配的 Tag/分支；支持 * 通配符。</p>
          </el-form-item>
          <el-form-item label="发布目标">
            <el-radio-group v-model="envForm.publish_target" :disabled="!canManageApp">
              <el-radio-button label="local">本机</el-radio-button>
              <el-radio-button label="remote">远程机器</el-radio-button>
            </el-radio-group>
          </el-form-item>
        </template>
        <template v-else>
        <el-form-item label="镜像仓库源">
          <el-select
            v-model="envForm.registry_id"
            placeholder="选择已接入的仓库"
            style="width: 100%"
            :disabled="!canManageApp"
          >
            <el-option
              v-for="r in registries"
              :key="r.id"
              :label="`${r.name} (${PROVIDER_LABELS[r.provider] || r.provider})`"
              :value="r.id"
            />
          </el-select>
          <div v-if="!registries.length" class="form-hint">
            请先在「密钥中心 → 仓库密钥」中添加 Harbor / 阿里云 / 腾讯云
          </div>
        </el-form-item>
        <el-form-item label="镜像路径">
          <el-autocomplete
            v-model="envForm.image_repo"
            :fetch-suggestions="searchImageRepos"
            placeholder="输入镜像名模糊搜索"
            style="width: 100%"
            clearable
            :trigger-on-focus="false"
            :disabled="!canManageApp"
            @select="onRepoSelect"
          />
        </el-form-item>
        <el-form-item label="Tag 过滤">
          <el-input
            v-model="envForm.image_tag_filter"
            placeholder="可选，如 v*,release-* 多个用逗号分隔"
            :disabled="!canManageApp"
          />
          <p class="field-hint">发布流水线中仅展示匹配的镜像 Tag；支持 * 通配符。</p>
        </el-form-item>
        <el-form-item label="端口映射">
          <el-input
            v-model="envForm.port_mappings"
            placeholder="8080:8080"
            :disabled="!canManageApp"
          />
        </el-form-item>
        <el-form-item label="网络模式">
          <el-select
            v-model="envForm.network_mode"
            filterable
            allow-create
            default-first-option
            style="width: 100%"
            :disabled="!canManageApp"
          >
            <el-option label="bridge（默认）" value="bridge" />
            <el-option label="host" value="host" />
            <el-option label="none" value="none" />
          </el-select>
        </el-form-item>
        <el-form-item label="启动参数">
          <el-input
            v-model="envForm.container_args"
            type="textarea"
            :rows="2"
            placeholder="--restart=always"
            :disabled="!canManageApp"
          />
        </el-form-item>
        </template>
        <template v-if="isRemotePublish">
        <el-form-item label="CMDB 子目录">
          <el-tree-select
            v-model="envForm.node_ids"
            :data="cmdbTree"
            node-key="id"
            multiple
            show-checkbox
            check-strictly
            filterable
            render-after-expand
            collapse-tags
            collapse-tags-tooltip
            :max-collapse-tags="3"
            :props="{ label: 'name', value: 'id', children: 'children' }"
            placeholder="选择子目录"
            class="cmdb-tree-select"
            :disabled="!canManageApp"
          />
        </el-form-item>
        <el-form-item label="单独宿主机">
          <el-select
            v-model="envForm.host_ids"
            multiple
            filterable
            style="width: 100%"
            :disabled="!canManageApp"
          >
            <el-option v-for="h in allHosts" :key="h.id" :label="`${h.name} (${h.hostname})`" :value="h.id" />
          </el-select>
        </el-form-item>
        </template>
        <el-form-item v-if="isGitDeploy" label="编译镜像">
          <el-input
            v-model="envForm.build_container_image"
            placeholder="如 maven:3.9-eclipse-temurin-17、node:20、mcr.microsoft.com/dotnet/sdk:8.0"
            :disabled="!canManageApp"
            clearable
          />
          <p class="field-hint">
            填写后 <code>#编译</code> 段在该镜像内执行（含 <code>docker build</code> 时会自动注入 docker CLI + socket）；
            <code>#发布</code> 段在 Worker 执行。镜像版本推荐 <code>{image_tag}</code> 或 <code>$IMAGE_TAG</code>。
          </p>
        </el-form-item>
        <el-form-item v-if="isGitDeploy" label="脚本" required>
          <el-input
            v-model="envForm.build_script"
            type="textarea"
            :rows="8"
            :disabled="!canManageApp"
          />
        </el-form-item>
        <el-form-item label="发布审批">
          <el-switch
            v-model="envForm.approval_required"
            :disabled="!canManageApp"
            active-text="启用"
            inactive-text="关闭"
          />
          <p class="field-hint">开启后，该任务环境的发布需 Webhook 验证码审批；请在「全局配置 → Webhook」配置通知地址。</p>
        </el-form-item>
        <el-form-item v-if="canManageApp">
          <el-button type="primary" :loading="saving" @click="saveEnv">
            {{ isNewEnv ? '创建任务' : '保存修改' }}
          </el-button>
        </el-form-item>
      </el-form>
    </template>
  </el-card>

  <el-dialog v-model="copyDialogVisible" title="复制任务到其他项目" width="480px" destroy-on-close>
    <p v-if="copySource && selectedApp" class="copy-dialog-desc">
      将复制应用「<strong>{{ selectedApp.name }}</strong>」下的任务
      「<strong>{{ envDisplayName(copySource.env_name) }} ({{ copySource.env_name }})</strong>」
      到所选项目（含发布方式、镜像/Git、脚本、主机绑定等）。
      目标项目无同名应用时将自动创建。
    </p>
    <el-form label-width="90px">
      <el-form-item label="目标项目" required>
        <el-select
          v-model="copyTargetIds"
          multiple
          filterable
          placeholder="选择一个或多个项目"
          style="width: 100%"
        >
          <el-option v-for="d in copyTargetOptions" :key="d.id" :label="d.name" :value="d.id" />
        </el-select>
        <p v-if="!copyTargetOptions.length" class="field-hint">没有其他可用项目</p>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="copyDialogVisible = false">取消</el-button>
      <el-button
        type="primary"
        :loading="copying"
        :disabled="!copyTargetIds.length"
        @click="confirmCopyEnv"
      >
        确认复制
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.env-filters {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 14px;
  padding: 10px 14px;
  border-radius: 8px;
  background: #fff;
  border: 1px solid var(--el-border-color-lighter);
}
.filter-label {
  font-size: 13px;
  color: var(--op-text-secondary, var(--el-text-color-secondary));
  white-space: nowrap;
}
.select-option-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}
.select-option-meta {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.copy-dialog-desc {
  margin: 0 0 16px;
  font-size: 14px;
  color: var(--op-text-secondary, var(--el-text-color-secondary));
  line-height: 1.6;
}
.field-hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--el-text-color-secondary);
}
.field-hint code {
  font-size: 11px;
  padding: 0 4px;
  border-radius: 3px;
  background: var(--el-fill-color-light);
}
.mono {
  font-family: ui-monospace, monospace;
}
.form-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  margin-bottom: 20px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}
.form-header-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.list-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}
.list-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
}
.env-code {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.form-title {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
}
.form-target {
  font-weight: 500;
  color: var(--el-text-color-secondary);
}
.form-sub {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.env-form {
  max-width: 720px;
}
.form-hint {
  font-size: 12px;
  color: var(--op-text-muted, var(--el-text-color-secondary));
  margin-top: 6px;
}
.cmdb-tree-select {
  width: 100%;
}
:deep(.cmdb-tree-select .el-select__wrapper) {
  min-height: 32px;
}
</style>
