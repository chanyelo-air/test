<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Folder, Monitor, Delete, Plus } from '@element-plus/icons-vue'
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

interface DockerBindingConfig {
  env: Array<{ key: string; value: string }>
  volumes: Array<{ source: string; target: string }>
  args: string
}

function defaultDockerConfig(): DockerBindingConfig {
  return { env: [], volumes: [], args: '' }
}

function dockerConfigFromApi(raw: Record<string, unknown> | null): DockerBindingConfig {
  if (!raw || typeof raw !== 'object') return defaultDockerConfig()
  const envArr: Array<{ key: string; value: string }> = []
  const rawEnv = raw.env
  if (rawEnv && typeof rawEnv === 'object' && !Array.isArray(rawEnv)) {
    for (const [key, value] of Object.entries(rawEnv as Record<string, unknown>)) {
      envArr.push({ key, value: String(value ?? '') })
    }
  }
  const volumesArr: Array<{ source: string; target: string }> = []
  const rawVolumes = raw.volumes
  if (Array.isArray(rawVolumes)) {
    for (const v of rawVolumes) {
      if (v && typeof v === 'object') {
        volumesArr.push({
          source: String((v as Record<string, unknown>).source ?? ''),
          target: String((v as Record<string, unknown>).target ?? ''),
        })
      }
    }
  }
  return {
    env: envArr,
    volumes: volumesArr,
    args: String(raw.args ?? ''),
  }
}

function dockerConfigToApi(config: DockerBindingConfig): Record<string, unknown> | null {
  const hasContent =
    config.env.some((e) => e.key || e.value) ||
    config.volumes.some((v) => v.source || v.target) ||
    config.args
  if (!hasContent) return null
  const envDict: Record<string, string> = {}
  for (const e of config.env) {
    if (e.key) envDict[e.key] = e.value
  }
  const volumesList = config.volumes
    .filter((v) => v.source || v.target)
    .map((v) => ({ source: v.source, target: v.target }))
  const result: Record<string, unknown> = {}
  if (Object.keys(envDict).length) result.env = envDict
  if (volumesList.length) result.volumes = volumesList
  if (config.args) result.args = config.args
  return Object.keys(result).length ? result : null
}

const apps = ref<any[]>([])
const allHosts = ref<any[]>([])
const cmdbTree = ref<any[]>([])
const registries = ref<ImageRegistry[]>([])
const gitRegistries = ref<Array<{ id: number; name: string }>>([])
const credentials = ref<any[]>([])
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
  deploy_type: 'docker' as 'docker' | 'git' | 'k8s',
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
  container_port: 80,
  network_mode: 'bridge',
  container_args: '',
  env_vars: [] as Array<{ key: string; value: string }>,
  volumes: [] as Array<{ source: string; target: string }>,
  host_ids: [] as number[],
  node_ids: [] as number[],
  // k8s fields
  kubeconfig_id: null as number | null,
  kubeconfig_context: '',
  k8s_namespace: '',
  k8s_service_enabled: false,
  k8s_service_type: 'ClusterIP',
  k8s_service_port: null as number | null,
  k8s_replicas: 1,
  k8s_strategy: 'rolling',
  k8s_canary_weight: null as number | null,
  k8s_health_check_path: '',
  k8s_readiness_probe_delay: null as number | null,
  k8s_configmap_enabled: false,
  k8s_configmap_data: null as Record<string, unknown> | null,
  k8s_pvc_enabled: false,
  k8s_pvc_size: '',
  k8s_pvc_storage_class: '',
  k8s_volume_mount_path: '',
  image_pull_secret_name: '',
})

const hostConfigs = ref<Record<number, DockerBindingConfig>>({})
const nodeConfigs = ref<Record<number, DockerBindingConfig>>({})
const hostBindingIds = ref<Record<number, number>>({})
const nodeBindingIds = ref<Record<number, number>>({})

const configDialogVisible = ref(false)
const configDialogTarget = ref<'host' | 'node'>('host')
const configDialogBindingId = ref(0)
const configDialogName = ref('')
const configForm = ref<DockerBindingConfig>(defaultDockerConfig())

const isGitDeploy = computed(() => envForm.value.deploy_type === 'git')
const isK8sDeploy = computed(() => envForm.value.deploy_type === 'k8s')
const isLocalPublish = computed(() => isGitDeploy.value && envForm.value.publish_target === 'local')
const isRemotePublish = computed(() => (!isGitDeploy.value && !isK8sDeploy.value) || envForm.value.publish_target === 'remote')
const kubeconfigCredentials = computed(() => credentials.value.filter((c: any) => c.cred_type === 'kubeconfig'))

function flattenTree(nodes: any[]): Map<number, string> {
  const map = new Map<number, string>()
  function walk(list: any[]) {
    for (const n of list) {
      map.set(n.id, n.name)
      if (n.children?.length) walk(n.children)
    }
  }
  walk(nodes)
  return map
}

const nodeNameMap = computed(() => flattenTree(cmdbTree.value))

const hostBindingRows = computed(() =>
  envForm.value.host_ids.map((id) => {
    const host = allHosts.value.find((h: any) => h.id === id)
    return {
      host_id: id,
      binding_id: hostBindingIds.value[id] || 0,
      name: host?.name ?? `#${id}`,
      hostname: host?.hostname ?? '',
      hasConfig: !!hostConfigs.value[id],
    }
  }),
)

const nodeBindingRows = computed(() =>
  envForm.value.node_ids.map((id) => {
    const name = nodeNameMap.value.get(id) ?? `#${id}`
    return {
      node_id: id,
      binding_id: nodeBindingIds.value[id] || 0,
      name,
      hasConfig: !!nodeConfigs.value[id],
    }
  }),
)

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
  if (type === 'k8s') return 'K8s'
  if (type === 'git') return 'Git'
  return 'Docker'
}

function deployTypeTag(type?: string) {
  if (type === 'k8s') return 'warning'
  if (type === 'git') return 'success'
  return 'info'
}

function defaultEnvForm() {
  return {
    deploy_type: 'docker' as 'docker' | 'git' | 'k8s',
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
    container_port: 80,
    network_mode: 'bridge',
    container_args: '',
    env_vars: [] as Array<{ key: string; value: string }>,
    volumes: [] as Array<{ source: string; target: string }>,
    host_ids: [] as number[],
    node_ids: [] as number[],
    // k8s fields
    kubeconfig_id: null as number | null,
    kubeconfig_context: '',
    k8s_namespace: '',
    k8s_service_enabled: false,
    k8s_service_type: 'ClusterIP',
    k8s_service_port: null as number | null,
    k8s_replicas: 1,
    k8s_strategy: 'rolling',
    k8s_canary_weight: null as number | null,
    k8s_health_check_path: '',
    k8s_readiness_probe_delay: null as number | null,
    k8s_configmap_enabled: false,
    k8s_configmap_data: null as Record<string, unknown> | null,
    k8s_pvc_enabled: false,
    k8s_pvc_size: '',
    k8s_pvc_storage_class: '',
    k8s_volume_mount_path: '',
    image_pull_secret_name: '',
  }
}

function loadEnvToForm(env: any) {
  envForm.value = {
    deploy_type: env.deploy_type === 'k8s' ? 'k8s' : env.deploy_type === 'git' ? 'git' : 'docker',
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
    env_vars: env.env_vars
      ? Object.entries(env.env_vars).map(([k, v]) => ({ key: k, value: String(v) }))
      : [],
    volumes: env.volumes
      ? env.volumes.map((v: any) => ({ source: v.source || '', target: v.target || '' }))
      : [],
    host_ids: env.publish_target === 'local' ? [] : [...(env.host_ids || [])],
    node_ids: env.publish_target === 'local' ? [] : [...(env.node_ids || [])].map((id: any) => Number(id)),
    // k8s
    kubeconfig_id: env.kubeconfig_id ?? null,
    kubeconfig_context: env.kubeconfig_context || '',
    k8s_namespace: env.k8s_namespace || '',
    k8s_service_enabled: !!env.k8s_service_enabled,
    k8s_service_type: env.k8s_service_type || 'ClusterIP',
    k8s_service_port: env.k8s_service_port ?? null,
    k8s_replicas: env.k8s_replicas || 1,
    k8s_strategy: env.k8s_strategy || 'rolling',
    k8s_canary_weight: env.k8s_canary_weight ?? null,
    k8s_health_check_path: env.k8s_health_check_path || '',
    k8s_readiness_probe_delay: env.k8s_readiness_probe_delay ?? null,
    k8s_configmap_enabled: !!env.k8s_configmap_enabled,
    k8s_configmap_data: env.k8s_configmap_data ? (typeof env.k8s_configmap_data === 'string' ? env.k8s_configmap_data : JSON.stringify(env.k8s_configmap_data, null, 2)) : null,
    k8s_pvc_enabled: !!env.k8s_pvc_enabled,
    k8s_pvc_size: env.k8s_pvc_size || '',
    k8s_pvc_storage_class: env.k8s_pvc_storage_class || '',
    k8s_volume_mount_path: env.k8s_volume_mount_path || '',
    image_pull_secret_name: env.image_pull_secret_name || '',
  }
  const hc: Record<number, DockerBindingConfig> = {}
  const hbIds: Record<number, number> = {}
  if (Array.isArray(env.host_bindings)) {
    for (const b of env.host_bindings) {
      if (b.host_id) {
        hc[b.host_id] = dockerConfigFromApi(b.config)
        if (b.id) hbIds[b.host_id] = b.id
      }
    }
  }
  hostConfigs.value = hc
  hostBindingIds.value = hbIds
  const nc: Record<number, DockerBindingConfig> = {}
  const nbIds: Record<number, number> = {}
  if (Array.isArray(env.node_bindings)) {
    for (const b of env.node_bindings) {
      if (b.node_id) {
        nc[b.node_id] = dockerConfigFromApi(b.config)
        if (b.id) nbIds[b.node_id] = b.id
      }
    }
  }
  nodeConfigs.value = nc
  nodeBindingIds.value = nbIds
}

async function loadGitRegistries() {
  try {
    const { data } = await registryApi.list()
    gitRegistries.value = data.filter((r) => r.provider === 'git').map((r) => ({ id: r.id, name: r.name }))
  } catch {
    gitRegistries.value = []
  }
}

async function loadCredentials() {
  try {
    const { data } = await cmdbApi.credentialsAll({ exclude_git: false })
    credentials.value = data.items
  } catch {
    credentials.value = []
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
  hostConfigs.value = {}
  nodeConfigs.value = {}
  hostBindingIds.value = {}
  nodeBindingIds.value = {}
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

function openConfigDialog(target: 'host' | 'node', id: number, name: string) {
  configDialogTarget.value = target
  configDialogBindingId.value = id
  configDialogName.value = name
  const configs = target === 'host' ? hostConfigs.value : nodeConfigs.value
  configForm.value = configs[id]
    ? JSON.parse(JSON.stringify(configs[id]))
    : defaultDockerConfig()
  configDialogVisible.value = true
}

function saveConfigDialog() {
  const configs =
    configDialogTarget.value === 'host' ? hostConfigs : nodeConfigs
  const apiConfig = dockerConfigToApi(configForm.value)
  if (apiConfig) {
    configs.value = { ...configs.value, [configDialogBindingId.value]: configForm.value }
  } else {
    const updated = { ...configs.value }
    delete updated[configDialogBindingId.value]
    configs.value = updated
  }
  configDialogVisible.value = false
}

function clearConfigDialog() {
  configForm.value = defaultDockerConfig()
}

function addEnvRow() {
  if (configForm.value.env.length && configForm.value.env[configForm.value.env.length - 1].key === '') return
  configForm.value.env.push({ key: '', value: '' })
}

function removeEnvRow(index: number) {
  configForm.value.env.splice(index, 1)
  if (!configForm.value.env.length) configForm.value.env.push({ key: '', value: '' })
}

function addVolumeRow() {
  if (configForm.value.volumes.length && configForm.value.volumes[configForm.value.volumes.length - 1].source === '' && configForm.value.volumes[configForm.value.volumes.length - 1].target === '') return
  configForm.value.volumes.push({ source: '', target: '' })
}

function removeVolumeRow(index: number) {
  configForm.value.volumes.splice(index, 1)
}

function removeHostBinding(hostId: number) {
  envForm.value.host_ids = envForm.value.host_ids.filter((id) => id !== hostId)
  const updated = { ...hostConfigs.value }
  delete updated[hostId]
  hostConfigs.value = updated
  const updatedIds = { ...hostBindingIds.value }
  delete updatedIds[hostId]
  hostBindingIds.value = updatedIds
}

function removeNodeBinding(nodeId: number) {
  envForm.value.node_ids = envForm.value.node_ids.filter((id) => id !== nodeId)
  const updated = { ...nodeConfigs.value }
  delete updated[nodeId]
  nodeConfigs.value = updated
  const updatedIds = { ...nodeBindingIds.value }
  delete updatedIds[nodeId]
  nodeBindingIds.value = updatedIds
}

async function saveEnv() {
  if (!projectStore.currentProjectId || !selectedAppId.value) return
  if (isRemotePublish.value && !isK8sDeploy.value && !envForm.value.host_ids.length && !envForm.value.node_ids.length) {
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
  const hostBindingsPayload = envForm.value.host_ids.map((id) => ({
    host_id: id,
    id: hostBindingIds.value[id] || undefined,
    config: dockerConfigToApi(hostConfigs.value[id] ?? defaultDockerConfig()),
  }))
  const nodeBindingsPayload = envForm.value.node_ids.map((id) => ({
    node_id: id,
    id: nodeBindingIds.value[id] || undefined,
    config: dockerConfigToApi(nodeConfigs.value[id] ?? defaultDockerConfig()),
  }))
  const plainHostIds = envForm.value.host_ids.filter((id) => !hostConfigs.value[id])
  const plainNodeIds = envForm.value.node_ids.filter((id) => !nodeConfigs.value[id])
  const payload = {
    ...envForm.value,
    env_vars: (() => {
      const dict: Record<string, string> = {}
      for (const e of envForm.value.env_vars) {
        if (e.key) dict[e.key] = e.value
      }
      return Object.keys(dict).length ? dict : null
    })(),
    volumes: envForm.value.volumes
      .filter(v => v.source || v.target)
      .map(v => ({ source: v.source, target: v.target })),
    host_ids: isLocalPublish.value ? [] : plainHostIds,
    node_ids: isLocalPublish.value ? [] : plainNodeIds,
    host_bindings: isLocalPublish.value ? [] : hostBindingsPayload.filter((b) => b.config !== null),
    node_bindings: isLocalPublish.value ? [] : nodeBindingsPayload.filter((b) => b.config !== null),
    ...(isGitDeploy.value
      ? {
          build_language: 'none',
          build_language_version: '',
          auto_install_runtime: false,
          git_workdir: null,
        }
      : {}),
    ...(isK8sDeploy.value
      ? {
          kubeconfig_id: envForm.value.kubeconfig_id,
          kubeconfig_context: envForm.value.kubeconfig_context || null,
          k8s_namespace: envForm.value.k8s_namespace,
          k8s_service_enabled: envForm.value.k8s_service_enabled,
          k8s_service_type: envForm.value.k8s_service_type || null,
          k8s_service_port: envForm.value.k8s_service_port || null,
          k8s_replicas: envForm.value.k8s_replicas || 1,
          k8s_strategy: envForm.value.k8s_strategy || 'rolling',
          k8s_canary_weight: envForm.value.k8s_canary_weight || null,
          k8s_health_check_path: envForm.value.k8s_health_check_path || null,
          k8s_readiness_probe_delay: envForm.value.k8s_readiness_probe_delay || null,
          k8s_configmap_enabled: envForm.value.k8s_configmap_enabled,
          k8s_configmap_data: (() => {
            const raw = envForm.value.k8s_configmap_data
            if (!raw) return null
            if (typeof raw === 'string') {
              try { return JSON.parse(raw) } catch { return null }
            }
            return raw
          })(),
          k8s_pvc_enabled: envForm.value.k8s_pvc_enabled,
          k8s_pvc_size: envForm.value.k8s_pvc_size || null,
          k8s_pvc_storage_class: envForm.value.k8s_pvc_storage_class || null,
          k8s_volume_mount_path: envForm.value.k8s_volume_mount_path || null,
          image_pull_secret_name: envForm.value.image_pull_secret_name || null,
          container_port: envForm.value.container_port,
          publish_target: 'remote',
          host_ids: [],
          node_ids: [],
          host_bindings: [],
          node_bindings: [],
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
  await Promise.all([loadRegistries(), loadCmdbTree(), loadGitRegistries(), loadCredentials(), envDefinitions.load()])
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
      hostConfigs.value = {}
      nodeConfigs.value = {}
      hostBindingIds.value = {}
      nodeBindingIds.value = {}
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
            <el-radio-button label="k8s">K8s 部署</el-radio-button>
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
        <template v-else-if="envForm.deploy_type === 'docker'">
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
        <el-form-item label="环境变量">
          <div class="kv-list">
            <div v-for="(item, idx) in envForm.env_vars" :key="idx" class="kv-row">
              <el-input v-model="item.key" placeholder="变量名" class="kv-key" :disabled="!canManageApp" />
              <el-input v-model="item.value" placeholder="变量值" class="kv-value" :disabled="!canManageApp" />
              <el-button link type="danger" :disabled="!canManageApp" @click="envForm.env_vars.splice(idx, 1)">
                <el-icon><Delete /></el-icon>
              </el-button>
            </div>
            <el-button v-if="canManageApp" link type="primary" @click="envForm.env_vars.push({ key: '', value: '' })">
              <el-icon><Plus /></el-icon> 添加变量
            </el-button>
          </div>
        </el-form-item>
        <el-form-item label="数据卷">
          <div class="kv-list">
            <div v-for="(item, idx) in envForm.volumes" :key="idx" class="kv-row">
              <el-input v-model="item.source" placeholder="源路径" class="kv-key" :disabled="!canManageApp" />
              <span class="kv-sep">:</span>
              <el-input v-model="item.target" placeholder="目标路径" class="kv-value" :disabled="!canManageApp" />
              <el-button link type="danger" :disabled="!canManageApp" @click="envForm.volumes.splice(idx, 1)">
                <el-icon><Delete /></el-icon>
              </el-button>
            </div>
            <el-button v-if="canManageApp" link type="primary" @click="envForm.volumes.push({ source: '', target: '' })">
              <el-icon><Plus /></el-icon> 添加数据卷
            </el-button>
          </div>
        </el-form-item>
        </template>
        <template v-else-if="isK8sDeploy">
          <el-form-item label="Kubeconfig 凭证">
            <el-select v-model="envForm.kubeconfig_id" clearable placeholder="选择 Kubeconfig 凭证" style="width: 100%" :disabled="!canManageApp">
              <el-option v-for="c in kubeconfigCredentials" :key="c.id" :label="c.name" :value="c.id" />
            </el-select>
            <p class="field-hint">在「密钥中心 → 凭证管理」中添加 Kubeconfig 类型凭证。</p>
          </el-form-item>
          <el-form-item label="K8s Context">
            <el-input v-model="envForm.kubeconfig_context" placeholder="可选，默认使用当前 context" :disabled="!canManageApp" />
          </el-form-item>
          <el-form-item label="命名空间" required>
            <el-input v-model="envForm.k8s_namespace" placeholder="如 production" :disabled="!canManageApp" />
          </el-form-item>
          <el-form-item label="容器端口">
            <el-input-number v-model="envForm.container_port" :min="1" :max="65535" :disabled="!canManageApp" />
          </el-form-item>
          <el-form-item label="副本数">
            <el-input-number v-model="envForm.k8s_replicas" :min="1" :max="100" :disabled="!canManageApp" />
          </el-form-item>
          <el-form-item label="部署策略">
            <el-radio-group v-model="envForm.k8s_strategy" :disabled="!canManageApp">
              <el-radio-button label="rolling">滚动更新</el-radio-button>
              <el-radio-button label="blue_green">蓝绿部署</el-radio-button>
              <el-radio-button label="canary">金丝雀发布</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item v-if="envForm.k8s_strategy === 'canary'" label="金丝雀权重">
            <el-input-number v-model="envForm.k8s_canary_weight" :min="1" :max="99" :disabled="!canManageApp" />
            <p class="field-hint">流量百分比，需 nginx-ingress 支持。</p>
          </el-form-item>
          <el-form-item label="健康检查路径">
            <el-input v-model="envForm.k8s_health_check_path" placeholder="/health" :disabled="!canManageApp" />
          </el-form-item>
          <el-form-item label="就绪延迟">
            <el-input-number v-model="envForm.k8s_readiness_probe_delay" :min="0" :max="300" :disabled="!canManageApp" />
            <p class="field-hint">探针初始延迟（秒）</p>
          </el-form-item>
          <el-divider content-position="left">服务</el-divider>
          <el-form-item label="启用 Service">
            <el-switch v-model="envForm.k8s_service_enabled" :disabled="!canManageApp" active-text="自动创建 Service" inactive-text="不创建" />
          </el-form-item>
          <template v-if="envForm.k8s_service_enabled">
            <el-form-item label="Service 类型">
              <el-select v-model="envForm.k8s_service_type" :disabled="!canManageApp" style="width: 200px">
                <el-option label="ClusterIP" value="ClusterIP" />
                <el-option label="NodePort" value="NodePort" />
                <el-option label="LoadBalancer" value="LoadBalancer" />
              </el-select>
            </el-form-item>
            <el-form-item label="Service 端口">
              <el-input-number v-model="envForm.k8s_service_port" :min="1" :max="65535" :disabled="!canManageApp" />
            </el-form-item>
          </template>
          <el-divider content-position="left">配置与存储</el-divider>
          <el-form-item label="ConfigMap">
            <el-switch v-model="envForm.k8s_configmap_enabled" :disabled="!canManageApp" active-text="自动创建 ConfigMap" inactive-text="不创建" />
          </el-form-item>
          <template v-if="envForm.k8s_configmap_enabled">
            <el-form-item label="配置数据">
              <el-input v-model="envForm.k8s_configmap_data" type="textarea" :rows="3" placeholder='{"key": "value"}' :disabled="!canManageApp" />
              <p class="field-hint">JSON 格式的配置键值对。</p>
            </el-form-item>
          </template>
          <el-form-item label="PVC">
            <el-switch v-model="envForm.k8s_pvc_enabled" :disabled="!canManageApp" active-text="自动创建 PVC" inactive-text="不创建" />
          </el-form-item>
          <template v-if="envForm.k8s_pvc_enabled">
            <el-form-item label="存储大小">
              <el-input v-model="envForm.k8s_pvc_size" placeholder="如 10Gi" style="width: 200px" :disabled="!canManageApp" />
            </el-form-item>
            <el-form-item label="StorageClass">
              <el-input v-model="envForm.k8s_pvc_storage_class" placeholder="可选" :disabled="!canManageApp" />
            </el-form-item>
          </template>
          <el-form-item label="挂载路径">
            <el-input v-model="envForm.k8s_volume_mount_path" placeholder="如 /data" :disabled="!canManageApp" />
          </el-form-item>
          <el-form-item label="拉取密钥">
            <el-input v-model="envForm.image_pull_secret_name" placeholder="可选，Private Registry 的 Secret 名称" :disabled="!canManageApp" />
          </el-form-item>
        </template>
        <template v-if="!isK8sDeploy && isRemotePublish">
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
          <el-table v-if="nodeBindingRows.length" :data="nodeBindingRows" size="small" class="binding-table">
            <el-table-column label="名称" min-width="140">
              <template #default="{ row }">
                <el-icon :size="14"><Folder /></el-icon>
                <span class="binding-name">{{ row.name }}</span>
              </template>
            </el-table-column>
            <el-table-column label="类型" width="80">
              <template #default>目录</template>
            </el-table-column>
            <el-table-column label="配置" width="90">
              <template #default="{ row }">
                <el-tag v-if="row.hasConfig" size="small" type="warning" effect="plain">已配置</el-tag>
                <span v-else class="text-muted">-</span>
              </template>
            </el-table-column>
            <el-table-column v-if="canManageApp" label="操作" width="154">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openConfigDialog('node', row.node_id, row.name)">配置</el-button>
                <el-button link type="danger" size="small" @click="removeNodeBinding(row.node_id)">移除</el-button>
              </template>
            </el-table-column>
          </el-table>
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
          <el-table v-if="hostBindingRows.length" :data="hostBindingRows" size="small" class="binding-table">
            <el-table-column label="名称" min-width="140">
              <template #default="{ row }">
                <el-icon :size="14"><Monitor /></el-icon>
                <span class="binding-name">{{ row.name }}</span>
              </template>
            </el-table-column>
            <el-table-column label="类型" width="80">
              <template #default>主机</template>
            </el-table-column>
            <el-table-column label="主机名" min-width="120">
              <template #default="{ row }">
                <span class="mono">{{ row.hostname }}</span>
              </template>
            </el-table-column>
            <el-table-column label="配置" width="90">
              <template #default="{ row }">
                <el-tag v-if="row.hasConfig" size="small" type="warning" effect="plain">已配置</el-tag>
                <span v-else class="text-muted">-</span>
              </template>
            </el-table-column>
            <el-table-column v-if="canManageApp" label="操作" width="154">
              <template #default="{ row }">
                <el-button link type="primary" size="small" @click="openConfigDialog('host', row.host_id, row.name)">配置</el-button>
                <el-button link type="danger" size="small" @click="removeHostBinding(row.host_id)">移除</el-button>
              </template>
            </el-table-column>
          </el-table>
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

  <el-dialog
    v-model="configDialogVisible"
    :title="`绑定配置 - ${configDialogName}`"
    width="600px"
    destroy-on-close
    @closed="configForm = defaultDockerConfig()"
  >
    <el-alert type="info" :closable="false" show-icon style="margin-bottom: 16px">
      端口映射、网络模式继承自任务默认配置；此处仅覆盖环境变量、数据卷和额外参数。
    </el-alert>
    <el-form :model="configForm" label-width="90px">
      <el-form-item label="环境变量">
        <div class="kv-list">
          <div
            v-for="(item, index) in configForm.env"
            :key="index"
            class="kv-row"
          >
            <el-input
              v-model="item.key"
              placeholder="变量名"
              class="kv-key"
            />
            <el-input
              v-model="item.value"
              placeholder="变量值"
              class="kv-value"
            />
            <el-button
              link
              type="danger"
              :disabled="configForm.env.length <= 1"
              @click="removeEnvRow(index)"
            >
              <el-icon><Delete /></el-icon>
            </el-button>
          </div>
          <el-button link type="primary" @click="addEnvRow">
            <el-icon><Plus /></el-icon>
            添加变量
          </el-button>
        </div>
      </el-form-item>
      <el-form-item label="数据卷">
        <div class="kv-list">
          <div
            v-for="(item, index) in configForm.volumes"
            :key="index"
            class="kv-row"
          >
            <el-input
              v-model="item.source"
              placeholder="源路径"
              class="kv-key"
            />
            <span class="kv-sep">:</span>
            <el-input
              v-model="item.target"
              placeholder="目标路径"
              class="kv-value"
            />
            <el-button
              link
              type="danger"
              @click="removeVolumeRow(index)"
            >
              <el-icon><Delete /></el-icon>
            </el-button>
          </div>
          <el-button link type="primary" @click="addVolumeRow">
            <el-icon><Plus /></el-icon>
            添加数据卷
          </el-button>
        </div>
      </el-form-item>
      <el-form-item label="额外参数">
        <el-input
          v-model="configForm.args"
          type="textarea"
          :rows="3"
          placeholder="--restart=always"
        />
      </el-form-item>
    </el-form>
    <div style="text-align: right; margin-top: 16px">
      <el-button @click="clearConfigDialog" type="warning" plain>清空配置</el-button>
    </div>
    <template #footer>
      <el-button @click="configDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveConfigDialog">保存</el-button>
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
  background: var(--el-bg-color);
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
.binding-table {
  margin-top: 10px;
  border-radius: 6px;
}
.binding-name {
  margin-left: 4px;
  font-size: 13px;
  font-weight: 500;
}
.text-muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.kv-list {
  width: 100%;
}
.kv-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 8px;
}
.kv-key {
  flex: 1;
  min-width: 0;
}
.kv-value {
  flex: 1;
  min-width: 0;
}
.kv-sep {
  font-weight: 600;
  color: var(--el-text-color-secondary);
  flex-shrink: 0;
}
</style>
