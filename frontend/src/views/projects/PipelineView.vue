<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowRight, Promotion } from '@element-plus/icons-vue'
import { pipelineApi, pipelineWsUrl, projectApi, type AppWithEnvs, type PipelineArtifactVersion, type PipelineRun } from '@/api'
import { parsePipelineWsMessage } from '@/utils/pipelineWs'
import { useAuthStore } from '@/stores/auth'
import { useEnvDefinitionsStore } from '@/stores/envDefinitions'
import { calcRunDurationSec, formatDurationSeconds, formatLocalDateTime, parseApiDate } from '@/utils/datetime'
import { useProjectStore } from '@/stores/project'

const router = useRouter()
const auth = useAuthStore()
const projectStore = useProjectStore()
const envDefinitions = useEnvDefinitionsStore()
const runs = ref<PipelineRun[]>([])
const apps = ref<AppWithEnvs[]>([])
const loading = ref(false)
const deployVisible = ref(false)
const deploying = ref(false)
const logDrawerVisible = ref(false)
const liveLogs = ref('')
const activeRun = ref<PipelineRun | null>(null)
const logBoxRef = ref<HTMLElement | null>(null)
const imageTags = ref<string[]>([])
const gitRefs = ref<Array<{ name: string; ref_type: 'tag' | 'branch' }>>([])
const tagsLoading = ref(false)
const tagsLoaded = ref(false)
const rollbacking = ref(false)
const rollbackDialogVisible = ref(false)
const rollbackVersionsLoading = ref(false)
const rollbackVersions = ref<PipelineArtifactVersion[]>([])
const rollbackContextRun = ref<PipelineRun | null>(null)
const selectedRollbackVersion = ref<PipelineArtifactVersion | null>(null)
const canceling = ref(false)
const approving = ref(false)
const selectedEnvName = ref<string | null>(null)
const selectedEnvId = ref<number | null>(null)
const durationNow = ref(Date.now())
const durationAnchors = ref(new Map<number, { baseSec: number; atMs: number }>())
let durationTimer: ReturnType<typeof setInterval> | null = null

const canApprove = computed(() => auth.hasPermission('pipeline:approve'))
const canDeploy = computed(() => auth.hasPermission('pipeline:deploy'))

const deployForm = ref({
  app_env_id: 0,
  image_tag: '',
  git_ref_type: 'tag' as 'tag' | 'branch',
})

const GIT_STEP_LABELS: Record<string, string> = {
  prepare: '准备环境',
  fetch: '拉取代码',
  compile: '编译',
  publish: '发布',
  script: '执行脚本',
}

const GIT_STEPS_LEGACY = [
  { key: 'prepare', label: '准备环境' },
  { key: 'fetch', label: '拉取代码' },
  { key: 'script', label: '执行脚本' },
]

const GIT_STEPS_SPLIT = [
  { key: 'prepare', label: '准备环境' },
  { key: 'fetch', label: '拉取代码' },
  { key: 'compile', label: '编译' },
  { key: 'publish', label: '发布' },
]

function displayBuildNumber(run: PipelineRun | null) {
  if (!run) return '-'
  if (run.build_number != null && run.build_number > 0) return run.build_number
  return '-'
}

function gitStepOrder(run: PipelineRun | null) {
  if (run?.current_step === 'script') return ['prepare', 'fetch', 'script']
  return ['prepare', 'fetch', 'compile', 'publish']
}

function usesSplitScriptSteps(run: PipelineRun | null) {
  if (!run || run.deploy_type !== 'git') return false
  if (run.current_step === 'script') return false
  return true
}

const STATUS_LABELS: Record<string, string> = {
  pending_approval: '待审批',
  pending: '等待中',
  queued: '排队中',
  running: '执行中',
  success: '成功',
  failed: '失败',
  rejected: '已驳回',
  rolled_back: '已回滚',
}

const STEP_LABELS: Record<string, string> = {
  pull: '拉取镜像',
  backup: '备份旧容器',
  start: '启动新容器',
  rollback: '回滚',
}

const STEPS = [
  { key: 'pull', label: '拉取镜像' },
  { key: 'backup', label: '备份旧容器' },
  { key: 'start', label: '启动新容器' },
  { key: 'rollback', label: '回滚' },
]

function detailSteps(run: PipelineRun | null) {
  if (run?.deploy_type === 'git') return usesSplitScriptSteps(run) ? GIT_STEPS_SPLIT : GIT_STEPS_LEGACY
  if (!run) return STEPS.slice(0, 3)
  const showRollback =
    run.current_step === 'rollback' || run.status === 'rolled_back' || run.status === 'failed'
  return showRollback ? STEPS : STEPS.slice(0, 3)
}

function stepLabel(stepKey: string, run: PipelineRun | null) {
  if (run?.deploy_type === 'git') return GIT_STEP_LABELS[stepKey] || stepKey
  return STEP_LABELS[stepKey] || stepKey
}

const envOptions = computed(() => {
  const opts: Array<{
    label: string
    value: number
    deploy_type?: string
    image_repo?: string
    registry_id?: number | null
    git_repo_url?: string | null
    git_ref_mode?: 'tag' | 'branch' | 'both'
    publish_target?: 'local' | 'remote'
  }> = []
  for (const app of apps.value) {
    for (const env of app.envs || []) {
      opts.push({
        label: `${app.name} / ${env.env_name}`,
        value: env.id,
        deploy_type: env.deploy_type || 'docker',
        image_repo: env.image_repo,
        registry_id: env.registry_id,
        git_repo_url: env.git_repo_url,
        git_ref_mode: env.git_ref_mode || 'both',
        publish_target: env.publish_target || 'remote',
      })
    }
  }
  return opts
})

const selectedDeployType = computed(() => {
  if (activeEnvGroup.value?.deployType === 'git') return 'git'
  const envId = deployForm.value.app_env_id || selectedEnvId.value
  const opt = envOptions.value.find((e) => e.value === envId)
  return opt?.deploy_type === 'git' ? 'git' : 'docker'
})

const activeGitRefMode = computed(() => {
  if (activeEnvGroup.value?.deployType === 'git') {
    const env = apps.value
      .flatMap((a) => a.envs || [])
      .find((e) => e.id === activeEnvGroup.value?.envId)
    return env?.git_ref_mode || 'both'
  }
  return selectedEnv.value?.git_ref_mode || 'both'
})

const filteredGitRefs = computed(() =>
  gitRefs.value.filter((item) => item.ref_type === deployForm.value.git_ref_type),
)

const selectedEnv = computed(() => envOptions.value.find((e) => e.value === deployForm.value.app_env_id))

const gitRefMode = computed(() => activeGitRefMode.value || selectedEnv.value?.git_ref_mode || 'both')
const showGitTagOption = computed(() => gitRefMode.value === 'both' || gitRefMode.value === 'tag')
const showGitBranchOption = computed(() => gitRefMode.value === 'both' || gitRefMode.value === 'branch')

const gitRefSelectLabel = computed(() => {
  if (gitRefMode.value === 'tag') return 'Tag'
  if (gitRefMode.value === 'branch') return '分支'
  return deployForm.value.git_ref_type === 'branch' ? '分支' : 'Tag'
})

const selectedEnvApprovalRequired = computed(() => {
  const envId = deployForm.value.app_env_id
  if (!envId) return false
  for (const app of apps.value) {
    const env = app.envs?.find((e) => e.id === envId)
    if (env) return !!env.approval_required
  }
  return false
})

interface EnvRunGroup {
  envId: number
  appId: number
  appName: string
  envName: string
  label: string
  approvalRequired: boolean
  imageRepo?: string
  registryId?: number | null
  deployType: 'docker' | 'git'
  gitRepoUrl?: string | null
  runs: PipelineRun[]
  runningCount: number
  pendingApprovalCount: number
  latestRun?: PipelineRun
}

const envRunGroups = computed<EnvRunGroup[]>(() => {
  const groups: EnvRunGroup[] = []
  for (const app of apps.value) {
    for (const env of app.envs || []) {
      const envRuns = runs.value
        .filter((r) => r.app_env_id === env.id)
        .sort((a, b) => (parseApiDate(b.created_at)?.getTime() ?? 0) - (parseApiDate(a.created_at)?.getTime() ?? 0))
      groups.push({
        envId: env.id,
        appId: app.id,
        appName: app.name,
        envName: env.env_name,
        label: `${app.name} / ${env.env_name}`,
        approvalRequired: !!env.approval_required,
        imageRepo: env.image_repo,
        registryId: env.registry_id,
        deployType: env.deploy_type === 'git' ? 'git' : 'docker',
        gitRepoUrl: env.git_repo_url,
        runs: envRuns,
        runningCount: envRuns.filter((r) => ['pending', 'queued', 'running'].includes(r.status)).length,
        pendingApprovalCount: envRuns.filter((r) => r.status === 'pending_approval').length,
        latestRun: envRuns[0],
      })
    }
  }
  return groups
})

function envDisplayName(name: string) {
  return envDefinitions.displayName(name)
}

interface EnvNameBucket {
  envName: string
  appCount: number
  runningCount: number
  pendingApprovalCount: number
  latestStatus?: string
}

const envNameBuckets = computed<EnvNameBucket[]>(() => {
  const map = new Map<string, EnvNameBucket>()
  for (const group of envRunGroups.value) {
    const bucket = map.get(group.envName) || {
      envName: group.envName,
      appCount: 0,
      runningCount: 0,
      pendingApprovalCount: 0,
    }
    bucket.appCount += 1
    bucket.runningCount += group.runningCount
    bucket.pendingApprovalCount += group.pendingApprovalCount
    if (group.latestRun && !bucket.latestStatus) {
      bucket.latestStatus = group.latestRun.status
    }
    map.set(group.envName, bucket)
  }
  return Array.from(map.values()).sort((a, b) => a.envName.localeCompare(b.envName))
})

const appsInSelectedEnv = computed(() => {
  if (!selectedEnvName.value) return []
  return envRunGroups.value.filter((g) => g.envName === selectedEnvName.value)
})

const envSelectOptions = computed(() =>
  envNameBuckets.value.map((bucket) => ({
    value: bucket.envName,
    label: `${envDisplayName(bucket.envName)} (${bucket.envName})`,
    appCount: bucket.appCount,
    pendingApprovalCount: bucket.pendingApprovalCount,
    runningCount: bucket.runningCount,
  })),
)

const appSelectOptions = computed(() =>
  appsInSelectedEnv.value.map((group) => ({
    value: group.envId,
    label: group.appName,
    pendingApprovalCount: group.pendingApprovalCount,
    runningCount: group.runningCount,
    latestStatus: group.latestRun?.status,
  })),
)

const activeEnvGroup = computed(() =>
  envRunGroups.value.find((g) => g.envId === selectedEnvId.value) || null,
)

const activeDeployIsGit = computed(() => activeEnvGroup.value?.deployType === 'git')

const filteredRuns = computed(() => activeEnvGroup.value?.runs || [])

let ws: WebSocket | null = null
let pollTimer: ReturnType<typeof setInterval> | null = null
let wsConnectTimer: ReturnType<typeof setTimeout> | null = null
let wsIntentionalClose = false

function stepStatus(stepKey: string, run: PipelineRun | null) {
  if (!run) return 'wait'
  const order =
    run.deploy_type === 'git'
      ? gitStepOrder(run)
      : ['pull', 'backup', 'start', 'rollback']
  const lastNormalStep = 'start'
  const cur = run.current_step || ''
  const curIdx = order.indexOf(cur)
  const idx = order.indexOf(stepKey)
  if (idx < 0) return 'wait'

  if (run.status === 'success') return 'success'
  if (run.status === 'rolled_back') {
    if (stepKey === 'rollback') return 'success'
    return idx <= order.indexOf(lastNormalStep) ? 'success' : 'wait'
  }

  if (stepKey === 'rollback') {
    if (cur !== 'rollback') return 'wait'
    if (run.status === 'failed') return 'error'
    if (run.status === 'running') return 'process'
    return 'wait'
  }

  if (cur === 'rollback') {
    return idx <= order.indexOf(lastNormalStep) ? 'success' : 'wait'
  }

  if (run.status === 'failed' && cur === stepKey) return 'error'
  if (idx < curIdx) return 'success'
  if (idx === curIdx && ['running', 'queued', 'pending'].includes(run.status)) return 'process'
  return 'wait'
}

function canRollback(run: PipelineRun) {
  if (!canDeploy.value) return false
  return ['success', 'failed', 'rolled_back'].includes(run.status)
}

function versionLabel(v: PipelineArtifactVersion) {
  if (v.deploy_type === 'git') {
    const refType = v.git_ref_type === 'tag' ? 'Tag' : '分支'
    return `${refType} ${v.image_tag}`
  }
  return v.resolved_image_ref || v.image_tag
}

async function openRollbackDialog(run: PipelineRun) {
  if (!projectStore.currentProjectId) return
  rollbackContextRun.value = run
  selectedRollbackVersion.value = null
  rollbackDialogVisible.value = true
  rollbackVersionsLoading.value = true
  try {
    const { data } = await pipelineApi.artifactVersions(projectStore.currentProjectId, run.app_env_id)
    rollbackVersions.value = data
    if (!data.length) {
      ElMessage.warning('暂无成功发布的历史版本')
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载历史版本失败')
    rollbackVersions.value = []
  } finally {
    rollbackVersionsLoading.value = false
  }
}

async function confirmRollbackToVersion() {
  if (!projectStore.currentProjectId || !rollbackContextRun.value || !selectedRollbackVersion.value) {
    ElMessage.warning('请选择要回滚的历史版本')
    return
  }
  const version = selectedRollbackVersion.value
  try {
    await ElMessageBox.confirm(
      `将重新发布到历史版本 Build #${version.build_number ?? version.run_id}（${versionLabel(version)}）。确认回滚？`,
      '回滚到历史版本',
      { type: 'warning' },
    )
  } catch {
    return
  }
  rollbacking.value = true
  try {
    const { data } = await pipelineApi.rollbackToVersion(
      projectStore.currentProjectId,
      rollbackContextRun.value.app_env_id,
      version.run_id,
    )
    rollbackDialogVisible.value = false
    activeRun.value = data
    liveLogs.value = data.logs || ''
    logDrawerVisible.value = true
    connectWs(data)
    ElMessage.success('回滚任务已提交')
    void load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '回滚失败')
  } finally {
    rollbacking.value = false
  }
}

async function backupContainerRollback(run: PipelineRun) {
  if (!projectStore.currentProjectId) return
  if (run.deploy_type === 'git') return
  try {
    await ElMessageBox.confirm(
      '将停止当前容器并恢复发布前备份的容器（*_backup）。此方式仅能恢复最近一次发布前的容器，确认继续？',
      '快速容器回滚',
      { type: 'warning' },
    )
  } catch {
    return
  }
  rollbacking.value = true
  try {
    const { data } = await pipelineApi.rollback(projectStore.currentProjectId, run.id)
    rollbackDialogVisible.value = false
    activeRun.value = data
    liveLogs.value = data.logs || ''
    logDrawerVisible.value = true
    connectWs(data)
    ElMessage.success('容器回滚任务已提交')
    void load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '回滚失败')
  } finally {
    rollbacking.value = false
  }
}

function canCancel(run: PipelineRun) {
  return ['pending', 'queued', 'running', 'pending_approval'].includes(run.status)
}

function canApproveRun(run: PipelineRun) {
  return canApprove.value && run.status === 'pending_approval'
}

function isRunFinished(status: string) {
  return ['success', 'failed', 'rolled_back', 'rejected'].includes(status)
}

function formatTime(value?: string) {
  return formatLocalDateTime(value)
}

function syncDurationAnchors(items: PipelineRun[]) {
  const now = Date.now()
  const next = new Map(durationAnchors.value)
  for (const run of items) {
    if (typeof run.elapsed_seconds === 'number' && !isRunFinished(run.status)) {
      next.set(run.id, { baseSec: run.elapsed_seconds, atMs: now })
    } else {
      next.delete(run.id)
    }
  }
  durationAnchors.value = next
}

function formatDuration(run: PipelineRun) {
  const anchor = durationAnchors.value.get(run.id)
  const sec = calcRunDurationSec(run, durationNow.value, anchor)
  if (sec === null) return '-'
  return formatDurationSeconds(sec)
}

function syncDurationTicker() {
  if (durationTimer) {
    clearInterval(durationTimer)
    durationTimer = null
  }
  const hasRunningInList = runs.value.some((r) => !isRunFinished(r.status))
  const hasRunningInDrawer =
    logDrawerVisible.value && activeRun.value && !isRunFinished(activeRun.value.status)
  if (!hasRunningInList && !hasRunningInDrawer) return
  durationTimer = setInterval(() => {
    durationNow.value = Date.now()
  }, 1000)
}

function statusTag(status: string) {
  const map: Record<string, string> = {
    success: 'success',
    failed: 'danger',
    rejected: 'danger',
    rolled_back: 'warning',
    pending_approval: 'warning',
    running: 'warning',
    queued: 'info',
    pending: 'info',
  }
  return map[status] || 'info'
}

async function scrollLogsToBottom() {
  await nextTick()
  const el = logBoxRef.value
  if (el) el.scrollTop = el.scrollHeight
}

async function load() {
  if (!projectStore.currentProjectId) return
  loading.value = true
  try {
    const pid = projectStore.currentProjectId
    const [runsRes, appsRes] = await Promise.all([pipelineApi.runs(pid), projectApi.appsWithEnvs(pid)])
    runs.value = runsRes.data
    syncDurationAnchors(runsRes.data)
    syncDurationTicker()
    apps.value = appsRes.data
    if (!envRunGroups.value.length) {
      selectedEnvName.value = null
      selectedEnvId.value = null
    } else {
      if (!selectedEnvName.value || !envNameBuckets.value.some((b) => b.envName === selectedEnvName.value)) {
        selectedEnvName.value = envNameBuckets.value[0]?.envName ?? null
      }
      const apps = appsInSelectedEnv.value
      if (!selectedEnvId.value || !apps.some((g) => g.envId === selectedEnvId.value)) {
        selectedEnvId.value = apps[0]?.envId ?? null
      }
    }
  } finally {
    loading.value = false
  }
}

async function fetchRunDetail(runId: number) {
  if (!projectStore.currentProjectId) return null
  const { data } = await pipelineApi.getRun(projectStore.currentProjectId, runId)
  return data
}

function onEnvChange(envName: string | null) {
  if (!envName) {
    selectedEnvId.value = null
    return
  }
  selectedEnvName.value = envName
  const apps = envRunGroups.value.filter((g) => g.envName === envName)
  selectedEnvId.value = apps[0]?.envId ?? null
}

function onAppChange(envId: number | null) {
  if (!envId) {
    selectedEnvId.value = null
    return
  }
  selectedEnvId.value = envId
  const group = envRunGroups.value.find((g) => g.envId === envId)
  if (group) selectedEnvName.value = group.envName
}

function openDeploy() {
  if (!envOptions.value.length) {
    ElMessage.warning('请先在「任务配置」中完成任务配置')
    return
  }
  const envId = selectedEnvId.value || envOptions.value[0]?.value || 0
  const env = envOptions.value.find((e) => e.value === envId)
  const defaultRefType = env?.git_ref_mode === 'branch' ? 'branch' : 'tag'
  deployForm.value = {
    app_env_id: envId,
    image_tag: '',
    git_ref_type: defaultRefType,
  }
  imageTags.value = []
  gitRefs.value = []
  tagsLoaded.value = false
  deployVisible.value = true
  if (env?.deploy_type === 'git') {
    void loadGitRefs(envId)
  } else if (env?.image_repo) {
    void loadImageTags(env.image_repo, env.registry_id)
  }
}

async function loadGitRefs(appEnvId: number) {
  if (!projectStore.currentProjectId) return
  tagsLoading.value = true
  tagsLoaded.value = false
  gitRefs.value = []
  deployForm.value.image_tag = ''
  try {
    const { data } = await pipelineApi.gitRefs(projectStore.currentProjectId, appEnvId)
    gitRefs.value = data.refs || []
    const matched = gitRefs.value.filter((item) => item.ref_type === deployForm.value.git_ref_type)
    if (matched.length) deployForm.value.image_tag = matched[0].name
  } catch (e: any) {
    gitRefs.value = []
    ElMessage.error(e.response?.data?.detail || '无法获取 Git 引用列表')
  } finally {
    tagsLoading.value = false
    tagsLoaded.value = true
  }
}

async function loadImageTags(imageRepo: string, registryId?: number | null) {
  tagsLoading.value = true
  tagsLoaded.value = false
  imageTags.value = []
  deployForm.value.image_tag = ''
  try {
    const { data } = await pipelineApi.harborTags(
      imageRepo,
      registryId ?? undefined,
      deployForm.value.app_env_id || undefined,
    )
    imageTags.value = data.tags || []
    if (data.registry_id && selectedEnv.value) {
      const envOpt = envOptions.value.find((e) => e.value === deployForm.value.app_env_id)
      if (envOpt && !envOpt.registry_id) envOpt.registry_id = data.registry_id
    }
    if (imageTags.value.length) {
      deployForm.value.image_tag = imageTags.value[0]
    }
  } catch (e: any) {
    imageTags.value = []
    ElMessage.error(e.response?.data?.detail || '无法获取镜像版本列表')
  } finally {
    tagsLoading.value = false
    tagsLoaded.value = true
  }
}

watch(
  () => deployForm.value.app_env_id,
  (id) => {
    deployForm.value.image_tag = ''
    const env = envOptions.value.find((e) => e.value === id)
    if (env?.deploy_type === 'git') {
      if (env.git_ref_mode === 'branch') deployForm.value.git_ref_type = 'branch'
      else if (env.git_ref_mode === 'tag') deployForm.value.git_ref_type = 'tag'
      void loadGitRefs(id)
    } else if (env?.image_repo) {
      void loadImageTags(env.image_repo, env.registry_id)
    } else {
      imageTags.value = []
      gitRefs.value = []
      tagsLoaded.value = false
    }
  },
)

watch(selectedEnvId, (envId) => {
  if (!envId) return
  deployForm.value.app_env_id = envId
  const env = envOptions.value.find((e) => e.value === envId)
  if (env?.deploy_type === 'git') {
    if (env.git_ref_mode === 'branch') deployForm.value.git_ref_type = 'branch'
    else if (env.git_ref_mode === 'tag') deployForm.value.git_ref_type = 'tag'
  }
})

watch(
  () => deployForm.value.git_ref_type,
  () => {
    deployForm.value.image_tag = ''
    const matched = filteredGitRefs.value
    if (matched.length) deployForm.value.image_tag = matched[0].name
  },
)

function clearWsConnectTimer() {
  if (wsConnectTimer) {
    clearTimeout(wsConnectTimer)
    wsConnectTimer = null
  }
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function startPolling(runId: number) {
  stopPolling()
  pollTimer = setInterval(async () => {
    try {
      const detail = await fetchRunDetail(runId)
      if (!detail) return
      activeRun.value = detail
      syncDurationAnchors([detail])
      liveLogs.value = detail.logs || ''
      await scrollLogsToBottom()
      if (isRunFinished(detail.status)) {
        stopPolling()
        await load()
      }
    } catch {
      /* ignore transient poll errors */
    }
  }, 500)
}

function closeWs() {
  wsIntentionalClose = true
  clearWsConnectTimer()
  if (ws) {
    ws.close()
    ws = null
  }
}

function connectWs(run: PipelineRun) {
  closeWs()
  wsIntentionalClose = false
  stopPolling()
  if (!projectStore.currentProjectId) return

  const runId = run.id
  // 先 HTTP 轮询，避免 WebSocket 鉴权/连接失败时日志停在空白
  startPolling(runId)

  const url = pipelineWsUrl(runId)
  ws = new WebSocket(url)

  const fallbackToPolling = () => {
    clearWsConnectTimer()
    if (activeRun.value && isRunFinished(activeRun.value.status)) return
    startPolling(runId)
  }

  ws.onopen = () => {
    clearWsConnectTimer()
    stopPolling()
  }

  ws.onmessage = async (ev) => {
    const msg = parsePipelineWsMessage(String(ev.data))
    if (!msg) return
    if (msg.event === 'update') {
      const merged = { ...activeRun.value, ...msg.data } as PipelineRun
      activeRun.value = merged
      syncDurationAnchors([merged])
      liveLogs.value = msg.data.logs || ''
      await scrollLogsToBottom()
      if (isRunFinished(msg.data.status)) {
        await load()
        closeWs()
        stopPolling()
      }
    }
  }

  ws.onerror = () => fallbackToPolling()

  ws.onclose = () => {
    ws = null
    clearWsConnectTimer()
    if (wsIntentionalClose) return
    if (activeRun.value && isRunFinished(activeRun.value.status)) return
    fallbackToPolling()
  }
}

async function triggerDeploy() {
  if (!projectStore.currentProjectId || !deployForm.value.app_env_id) {
    ElMessage.warning('请选择应用环境')
    return
  }
  if (!deployForm.value.image_tag) {
    ElMessage.warning(selectedDeployType.value === 'git' ? '请选择 Git Tag 或分支' : '请选择镜像版本')
    return
  }
  if (selectedDeployType.value === 'git') {
    if (!filteredGitRefs.value.some((item) => item.name === deployForm.value.image_tag)) {
      ElMessage.warning('请选择有效的 Git Tag 或分支')
      return
    }
  } else if (!imageTags.value.some((t) => t === deployForm.value.image_tag)) {
    ElMessage.warning('请选择有效的镜像版本')
    return
  }
  deploying.value = true
  try {
    const payload =
      selectedDeployType.value === 'git'
        ? {
            app_env_id: deployForm.value.app_env_id,
            image_tag: deployForm.value.image_tag,
            git_ref_type: deployForm.value.git_ref_type,
          }
        : deployForm.value
    const { data } = await pipelineApi.trigger(projectStore.currentProjectId, payload)
    deployVisible.value = false
    activeRun.value = data
    liveLogs.value = data.logs || '等待执行...'
    logDrawerVisible.value = true
    connectWs(data)
    ElMessage.success(
      data.status === 'pending_approval'
        ? '已提交发布申请，验证码已通过 Webhook 发送'
        : '发布任务已提交',
    )
    if (data.app_env_id) {
      selectedEnvId.value = data.app_env_id
      const group = envRunGroups.value.find((g) => g.envId === data.app_env_id)
      if (group) selectedEnvName.value = group.envName
    }
    void load()
    void scrollLogsToBottom()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '发布失败')
  } finally {
    deploying.value = false
  }
}

async function approveRun(run: PipelineRun) {
  if (!projectStore.currentProjectId) return
  try {
    const { value } = await ElMessageBox.prompt('请输入 Webhook 收到的验证码', '验证码审批', {
      confirmButtonText: '确认发布',
      cancelButtonText: '取消',
      inputPlaceholder: '8–12 位字母数字验证码',
      inputPattern: /^[0-9A-Z]{8,12}$/i,
      inputErrorMessage: '请输入 8–12 位字母或数字验证码',
    })
    approving.value = true
    const { data } = await pipelineApi.approve(projectStore.currentProjectId, run.id, {
      verification_code: value.trim(),
    })
    activeRun.value = data
    liveLogs.value = data.logs || ''
    logDrawerVisible.value = true
    connectWs(data)
    ElMessage.success('验证码正确，发布任务已开始执行')
    void load()
  } catch (e: any) {
    if (e !== 'cancel' && e?.action !== 'cancel') {
      ElMessage.error(e.response?.data?.detail || '审批失败')
    }
  } finally {
    approving.value = false
  }
}

async function resendApprovalCode(run: PipelineRun) {
  if (!projectStore.currentProjectId) return
  approving.value = true
  try {
    const { data } = await pipelineApi.resendApprovalCode(projectStore.currentProjectId, run.id)
    activeRun.value = data
    liveLogs.value = data.logs || ''
    ElMessage.success('验证码已重新发送')
    void load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '重发失败')
  } finally {
    approving.value = false
  }
}

async function rejectRun(run: PipelineRun) {
  if (!projectStore.currentProjectId) return
  try {
    const { value } = await ElMessageBox.prompt('请填写驳回原因', '驳回发布', {
      confirmButtonText: '驳回',
      cancelButtonText: '取消',
      inputPlaceholder: '驳回原因',
      inputValidator: (v) => !!(v && v.trim()) || '请填写驳回原因',
    })
    approving.value = true
    const { data } = await pipelineApi.reject(projectStore.currentProjectId, run.id, {
      comment: value.trim(),
    })
    activeRun.value = data
    liveLogs.value = data.logs || ''
    logDrawerVisible.value = true
    ElMessage.success('已驳回该发布申请')
    void load()
  } catch (e: any) {
    if (e !== 'cancel' && e?.action !== 'cancel') {
      ElMessage.error(e.response?.data?.detail || '驳回失败')
    }
  } finally {
    approving.value = false
  }
}

async function cancelRun(run: PipelineRun) {
  if (!projectStore.currentProjectId) return
  try {
    await ElMessageBox.confirm(
      '确认取消该发布任务？取消后可重新发布。若 npm/docker 仍在后台运行，可能需在服务器执行 docker kill 或 restart celery。',
      '取消任务',
      { type: 'warning' },
    )
  } catch {
    return
  }
  canceling.value = true
  try {
    const { data } = await pipelineApi.cancel(projectStore.currentProjectId, run.id)
    activeRun.value = data
    liveLogs.value = data.logs || liveLogs.value
    logDrawerVisible.value = true
    closeWs()
    stopPolling()
    ElMessage.success('任务已取消')
    void load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '取消失败')
  } finally {
    canceling.value = false
  }
}

async function rollbackRun(run: PipelineRun) {
  await openRollbackDialog(run)
}

async function viewRun(run: PipelineRun) {
  logDrawerVisible.value = true
  activeRun.value = run
  syncDurationAnchors([run])
  liveLogs.value = run.logs || liveLogs.value || ''

  const streaming =
    run.status === 'running' ||
    run.status === 'queued' ||
    run.status === 'pending' ||
    run.status === 'pending_approval'
  if (streaming) {
    connectWs(run)
  } else {
    closeWs()
    stopPolling()
  }

  if (!projectStore.currentProjectId) {
    if (!liveLogs.value) liveLogs.value = '暂无日志'
    return
  }

  try {
    const detail = await fetchRunDetail(run.id)
    if (!detail) {
      if (!liveLogs.value) liveLogs.value = '暂无日志'
      return
    }
    activeRun.value = detail
    syncDurationAnchors([detail])
    liveLogs.value = detail.logs || liveLogs.value || '暂无日志'
    await scrollLogsToBottom()
    if (
      detail.status === 'running' ||
      detail.status === 'queued' ||
      detail.status === 'pending' ||
      detail.status === 'pending_approval'
    ) {
      connectWs(detail)
    } else {
      closeWs()
      stopPolling()
    }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || e.message || '加载发布详情失败')
    if (!liveLogs.value) liveLogs.value = '加载失败，请稍后重试'
  }
}

function goConfigApps() {
  router.push('/projects/envs')
}

onMounted(() => {
  void envDefinitions.load()
  load()
})
watch(logDrawerVisible, () => syncDurationTicker())
watch(
  () => activeRun.value?.status,
  () => syncDurationTicker(),
)
watch(() => projectStore.currentProjectId, load)
onUnmounted(() => {
  closeWs()
  stopPolling()
  clearWsConnectTimer()
  if (durationTimer) clearInterval(durationTimer)
})
</script>

<template>
  <div class="pipeline-page">
  <div class="pipeline-filters op-glass-panel">
    <span class="filter-label">环境</span>
    <el-select
      :model-value="selectedEnvName"
      placeholder="选择环境"
      style="width: 220px"
      :disabled="!envSelectOptions.length"
      clearable
      @change="onEnvChange"
    >
      <el-option v-for="opt in envSelectOptions" :key="opt.value" :label="opt.label" :value="opt.value">
        <div class="select-option-row">
          <span>{{ opt.label }}</span>
          <span class="select-option-meta">
            {{ opt.appCount }} 应用
            <el-tag v-if="opt.pendingApprovalCount" type="warning" size="small" effect="plain">待审批</el-tag>
            <el-tag v-else-if="opt.runningCount" type="warning" size="small" effect="plain">执行中</el-tag>
          </span>
        </div>
      </el-option>
    </el-select>

    <span class="filter-label">应用</span>
    <el-select
      :model-value="selectedEnvId"
      placeholder="选择应用"
      style="width: 240px"
      :disabled="!selectedEnvName || !appSelectOptions.length"
      clearable
      @change="onAppChange"
    >
      <el-option v-for="opt in appSelectOptions" :key="opt.value" :label="opt.label" :value="opt.value">
        <div class="select-option-row">
          <span>{{ opt.label }}</span>
          <span class="select-option-meta">
            <el-tag v-if="opt.pendingApprovalCount" type="warning" size="small" effect="plain">待审批</el-tag>
            <el-tag v-else-if="opt.runningCount" type="warning" size="small" effect="plain">执行中</el-tag>
            <el-tag
              v-else-if="opt.latestStatus"
              :type="statusTag(opt.latestStatus)"
              size="small"
              effect="plain"
            >
              {{ STATUS_LABELS[opt.latestStatus] || opt.latestStatus }}
            </el-tag>
          </span>
        </div>
      </el-option>
    </el-select>
  </div>

  <el-card v-loading="loading" class="main-card op-glass-panel" shadow="never">
    <div class="page-toolbar">
      <div class="toolbar-left">
        <template v-if="activeEnvGroup">
          <div class="toolbar-title-block">
            <h3 class="toolbar-title">{{ activeEnvGroup.appName }}</h3>
            <p class="toolbar-sub">
              {{ envDisplayName(activeEnvGroup.envName) }}
              <span v-if="activeDeployIsGit && activeEnvGroup.gitRepoUrl" class="mono"> · {{ activeEnvGroup.gitRepoUrl }}</span>
              <span v-else-if="activeEnvGroup.imageRepo" class="mono"> · {{ activeEnvGroup.imageRepo }}</span>
            </p>
          </div>
          <el-tag v-if="activeDeployIsGit" type="success" size="small">Git</el-tag>
          <el-tag v-else type="info" size="small">Docker</el-tag>
          <el-tag v-if="activeEnvGroup.approvalRequired" type="warning" size="small">发布审批</el-tag>
          <span v-if="activeEnvGroup.runningCount" class="running-hint">有任务执行中</span>
        </template>
        <span v-else-if="!loading" class="toolbar-placeholder">请选择环境和应用</span>
      </div>
      <el-button type="primary" :disabled="!activeEnvGroup" @click="openDeploy">
        <el-icon class="btn-icon"><Promotion /></el-icon>
        {{ activeDeployIsGit ? 'Build' : '触发发布' }}
      </el-button>
    </div>

    <el-empty
      v-if="!loading && !envRunGroups.length"
      description="请先在「任务配置」中完成配置"
    >
      <el-button type="primary" @click="goConfigApps">去任务配置</el-button>
    </el-empty>

    <el-empty
      v-else-if="!loading && activeEnvGroup && !filteredRuns.length"
      description="该应用暂无发布记录"
    >
      <el-button type="primary" @click="openDeploy">立即发布</el-button>
    </el-empty>

    <el-table v-else-if="activeEnvGroup" :data="filteredRuns" stripe class="run-table">
      <el-table-column label="#" width="56">
        <template #default="{ row }">{{ displayBuildNumber(row) }}</template>
      </el-table-column>
      <el-table-column :label="activeDeployIsGit ? 'Git 引用' : '镜像版本'" min-width="200">
        <template #default="{ row }">
          <div v-if="row.deploy_type === 'git'" class="mono">
            {{ row.git_ref_type || 'ref' }}:{{ row.image_tag }}
          </div>
          <div v-else class="mono">{{ row.image_repo || activeEnvGroup.imageRepo || '-' }}:{{ row.image_tag }}</div>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90">
        <template #default="{ row }">
          <el-tag :type="statusTag(row.status)" size="small">
            {{ STATUS_LABELS[row.status] || row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="步骤" width="110">
        <template #default="{ row }">
          {{ stepLabel(row.current_step || '', row) || row.current_step || '-' }}
        </template>
      </el-table-column>
      <el-table-column label="耗时" width="100">
        <template #default="{ row }">{{ formatDuration(row) }}</template>
      </el-table-column>
      <el-table-column label="操作人" width="100" prop="triggered_by_username" />
      <el-table-column label="开始时间" width="168">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="260" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="viewRun(row)">详情</el-button>
          <el-button
            v-if="canCancel(row)"
            link
            type="danger"
            :loading="canceling && activeRun?.id === row.id"
            @click="cancelRun(row)"
          >
            取消
          </el-button>
          <el-button
            v-if="canApproveRun(row)"
            link
            type="success"
            :loading="approving && activeRun?.id === row.id"
            @click="approveRun(row)"
          >
            验证码发布
          </el-button>
          <el-button
            v-if="canApproveRun(row)"
            link
            type="danger"
            :loading="approving && activeRun?.id === row.id"
            @click="rejectRun(row)"
          >
            驳回
          </el-button>
          <el-button
            v-if="canRollback(row)"
            link
            type="warning"
            :loading="rollbacking && activeRun?.id === row.id"
            @click="rollbackRun(row)"
          >
            回滚
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-card>

  <el-dialog
    v-model="deployVisible"
    :title="selectedDeployType === 'git' ? 'Build with Parameters' : '触发容器发布'"
    width="480px"
    class="jenkins-deploy-dialog"
  >
    <el-alert
      v-if="selectedEnvApprovalRequired"
      type="warning"
      :closable="false"
      title="该应用已启用发布审批，提交后将发送 Webhook 验证码"
      style="margin-bottom: 16px"
    />
    <el-alert
      v-if="!activeEnvGroup && !envOptions.length"
      type="warning"
      :closable="false"
      title="当前目录下没有可发布的环境"
      description="请先在「任务配置」中配置镜像路径，并在「密钥中心 → 仓库密钥」绑定仓库源与宿主机。"
      style="margin-bottom: 16px"
    />
    <el-form v-else label-width="88px" class="jenkins-deploy-form">
      <el-form-item v-if="activeEnvGroup" label="任务">
        <div class="deploy-target">
          <span class="deploy-target-env">{{ envDisplayName(activeEnvGroup.envName) }}</span>
          <el-icon class="deploy-target-sep"><ArrowRight /></el-icon>
          <span class="deploy-target-app">{{ activeEnvGroup.appName }}</span>
        </div>
      </el-form-item>
      <el-form-item v-else label="应用环境" required>
        <el-select v-model="deployForm.app_env_id" style="width: 100%">
          <el-option v-for="e in envOptions" :key="e.value" :label="e.label" :value="e.value" />
        </el-select>
      </el-form-item>
      <template v-if="selectedDeployType === 'git'">
        <el-form-item v-if="gitRefMode === 'both'" label="类型">
          <el-radio-group v-model="deployForm.git_ref_type" size="small">
            <el-radio-button v-if="showGitTagOption" label="tag">Tag</el-radio-button>
            <el-radio-button v-if="showGitBranchOption" label="branch">分支</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="gitRefSelectLabel" required class="jenkins-ref-item">
          <el-select
            v-model="deployForm.image_tag"
            filterable
            style="width: 100%"
            :placeholder="`请选择 ${gitRefSelectLabel}`"
            :loading="tagsLoading"
            :disabled="tagsLoading || !filteredGitRefs.length"
            :no-data-text="tagsLoading ? '加载中…' : '暂无可用引用'"
          >
            <el-option v-for="item in filteredGitRefs" :key="item.name" :label="item.name" :value="item.name" />
          </el-select>
          <el-button
            link
            type="primary"
            :loading="tagsLoading"
            :disabled="!deployForm.app_env_id"
            @click="loadGitRefs(deployForm.app_env_id)"
          >
            刷新
          </el-button>
        </el-form-item>
      </template>
      <el-form-item v-else-if="selectedEnv?.image_repo" label="镜像路径">
        <span class="mono">{{ selectedEnv.image_repo }}</span>
      </el-form-item>
      <template v-if="selectedDeployType !== 'git'">
      <el-form-item label="镜像版本" required>
        <div class="tag-row">
          <el-select
            v-model="deployForm.image_tag"
            filterable
            style="flex: 1"
            placeholder="请选择镜像版本"
            :loading="tagsLoading"
            :disabled="tagsLoading || !imageTags.length"
            no-data-text="暂无版本，请先推送镜像后刷新"
          >
            <el-option v-for="t in imageTags" :key="t" :label="t" :value="t" />
          </el-select>
          <el-button
            :loading="tagsLoading"
            :disabled="!selectedEnv?.image_repo"
            @click="loadImageTags(selectedEnv!.image_repo!, selectedEnv?.registry_id)"
          >
            刷新
          </el-button>
        </div>
        <div v-if="tagsLoaded && !imageTags.length" class="form-hint">
          未获取到版本列表，请确认镜像路径正确且已 push 过镜像，然后点击刷新
        </div>
      </el-form-item>
      </template>
    </el-form>
    <template #footer>
      <div class="jenkins-dialog-footer">
        <el-button @click="deployVisible = false">Cancel</el-button>
        <el-button v-if="!activeEnvGroup && !envOptions.length" type="primary" @click="goConfigApps">去配置</el-button>
        <el-button v-else type="success" :loading="deploying" @click="triggerDeploy">
          <el-icon class="btn-icon"><Promotion /></el-icon>
          {{ selectedEnvApprovalRequired ? '提交申请' : 'Build' }}
        </el-button>
      </div>
    </template>
  </el-dialog>

  <el-dialog v-model="rollbackDialogVisible" title="回滚到历史版本" width="720px" destroy-on-close>
    <el-alert
      type="info"
      :closable="false"
      title="选择一次成功发布的历史版本，系统将按该版本的镜像 Tag / Git 引用重新部署。"
      style="margin-bottom: 12px"
    />
    <el-table
      v-loading="rollbackVersionsLoading"
      :data="rollbackVersions"
      stripe
      highlight-current-row
      empty-text="暂无历史版本（仅成功发布会留存制品信息）"
      @current-change="(row: PipelineArtifactVersion | undefined) => { selectedRollbackVersion = row || null }"
    >
      <el-table-column label="Build" width="72">
        <template #default="{ row }">#{{ row.build_number && row.build_number > 0 ? row.build_number : row.run_id }}</template>
      </el-table-column>
      <el-table-column label="版本" min-width="200">
        <template #default="{ row }">
          <span class="mono">{{ versionLabel(row) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="88">
        <template #default="{ row }">
          <el-tag size="small" type="info">{{ row.artifact_type || row.deploy_type }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="Commit" width="100" show-overflow-tooltip>
        <template #default="{ row }">
          <span v-if="row.git_commit_sha" class="mono">{{ row.git_commit_sha.slice(0, 8) }}</span>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column label="发布时间" width="160">
        <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="操作人" width="100" prop="triggered_by_username" />
      <el-table-column label="" width="72">
        <template #default="{ row }">
          <el-tag v-if="row.is_latest_success" size="small" type="success">当前</el-tag>
        </template>
      </el-table-column>
    </el-table>
    <template #footer>
      <div class="jenkins-dialog-footer">
        <el-button
          v-if="rollbackContextRun && rollbackContextRun.deploy_type !== 'git'"
          link
          type="warning"
          :loading="rollbacking"
          @click="backupContainerRollback(rollbackContextRun!)"
        >
          快速恢复 *_backup 容器
        </el-button>
        <div style="flex: 1" />
        <el-button @click="rollbackDialogVisible = false">取消</el-button>
        <el-button
          type="warning"
          :loading="rollbacking"
          :disabled="!selectedRollbackVersion"
          @click="confirmRollbackToVersion"
        >
          回滚到所选版本
        </el-button>
      </div>
    </template>
  </el-dialog>

  <el-drawer v-model="logDrawerVisible" size="52%" class="pipeline-drawer">
    <template #header>
      <div class="drawer-header" v-if="activeRun">
        <span class="drawer-title">发布详情</span>
        <span class="drawer-run-id">#{{ displayBuildNumber(activeRun) }}</span>
      </div>
      <span v-else>发布详情</span>
    </template>
    <div v-if="activeRun" class="drawer-body">
      <div class="run-summary">
        <div class="run-summary-top">
          <div>
            <div class="run-app-name">{{ activeRun.app_name }} / {{ activeRun.env_name }}</div>
            <div class="run-image mono">
              <template v-if="activeRun.deploy_type === 'git'">
                {{ activeRun.git_ref_type || 'git' }}:{{ activeRun.image_tag }}
                <span class="build-id"> · #{{ displayBuildNumber(activeRun) }}</span>
              </template>
              <template v-else>{{ activeRun.resolved_image_ref || `${activeRun.image_repo}:${activeRun.image_tag}` }}</template>
            </div>
            <div v-if="activeRun.git_commit_sha || activeRun.artifact_type || activeRun.rollback_source_run_id" class="run-artifact mono">
              <span v-if="activeRun.git_commit_sha">commit {{ activeRun.git_commit_sha.slice(0, 8) }}</span>
              <span v-if="activeRun.artifact_type"> · 制品 {{ activeRun.artifact_type }}</span>
              <span v-if="activeRun.rollback_source_run_id"> · 回滚自 #{{ activeRun.rollback_source_run_id }}</span>
            </div>
          </div>
          <el-tag :type="statusTag(activeRun.status)" effect="light" round>
            {{ STATUS_LABELS[activeRun.status] || activeRun.status }}
          </el-tag>
        </div>
        <div class="run-summary-meta">
          <div class="meta-item">
            <span class="meta-label">当前步骤</span>
            <span class="meta-value">
              {{
                activeRun.status === 'pending_approval'
                  ? '待审批'
                  : stepLabel(activeRun.current_step || '', activeRun) || activeRun.current_step || '准备中'
              }}
            </span>
          </div>
          <div v-if="activeRun.deploy_type === 'git'" class="meta-item">
            <span class="meta-label">Build</span>
            <span class="meta-value mono">#{{ displayBuildNumber(activeRun) }}</span>
          </div>
          <div v-if="activeRun.deploy_type === 'git' && activeRun.publish_target" class="meta-item">
            <span class="meta-label">发布目标</span>
            <span class="meta-value">{{ activeRun.publish_target === 'local' ? '本机' : '远程' }}</span>
          </div>
          <div class="meta-item">
            <span class="meta-label">耗时</span>
            <span class="meta-value">{{ formatDuration(activeRun) }}</span>
          </div>
          <div v-if="activeRun.triggered_by_username" class="meta-item">
            <span class="meta-label">操作人</span>
            <span class="meta-value">{{ activeRun.triggered_by_username }}</span>
          </div>
          <div v-if="activeRun.created_at" class="meta-item">
            <span class="meta-label">开始时间</span>
            <span class="meta-value">{{ formatTime(activeRun.created_at) }}</span>
          </div>
          <div v-if="activeRun.approved_by_username" class="meta-item">
            <span class="meta-label">审批人</span>
            <span class="meta-value">{{ activeRun.approved_by_username }}</span>
          </div>
          <div v-if="activeRun.approved_at" class="meta-item">
            <span class="meta-label">审批时间</span>
            <span class="meta-value">{{ formatTime(activeRun.approved_at) }}</span>
          </div>
        </div>
        <div v-if="activeRun.approval_comment" class="approval-comment">
          审批备注：{{ activeRun.approval_comment }}
        </div>
        <div v-if="canApproveRun(activeRun)" class="run-summary-actions approval-actions">
          <el-button type="success" :loading="approving" @click="approveRun(activeRun)">输入验证码发布</el-button>
          <el-button plain :loading="approving" @click="resendApprovalCode(activeRun)">重发验证码</el-button>
          <el-button type="danger" plain :loading="approving" @click="rejectRun(activeRun)">驳回</el-button>
        </div>
        <div v-else-if="canCancel(activeRun)" class="run-summary-actions">
          <el-button type="danger" plain :loading="canceling" @click="cancelRun(activeRun)">取消任务</el-button>
        </div>
        <div v-else-if="canRollback(activeRun)" class="run-summary-actions">
          <el-button type="warning" plain :loading="rollbacking" @click="rollbackRun(activeRun)">
            回滚
          </el-button>
        </div>
      </div>

      <div v-if="activeRun.status === 'pending_approval'" class="approval-pending-banner">
        验证码已通过 Webhook 发送，审批人在平台输入正确验证码后即可开始发布
      </div>

      <div v-if="activeRun.status !== 'pending_approval' && activeRun.status !== 'rejected'" class="step-bar">
        <div
          v-for="(s, idx) in detailSteps(activeRun)"
          :key="s.key"
          class="step-bar-item"
          :class="[`is-${stepStatus(s.key, activeRun)}`, { 'is-last': idx === detailSteps(activeRun).length - 1 }]"
        >
          <div class="step-bar-track">
            <div v-if="idx > 0" class="step-bar-line step-bar-line--left" />
            <div class="step-bar-dot">
              <span v-if="stepStatus(s.key, activeRun) === 'success'">✓</span>
              <span v-else-if="stepStatus(s.key, activeRun) === 'error'">!</span>
              <span v-else-if="stepStatus(s.key, activeRun) === 'process'" class="step-dot-pulse" />
              <span v-else>{{ idx + 1 }}</span>
            </div>
            <div v-if="idx < detailSteps(activeRun).length - 1" class="step-bar-line step-bar-line--right" />
          </div>
          <span class="step-bar-label">{{ s.label }}</span>
        </div>
      </div>

      <div class="log-section">
        <div class="log-section-header">执行日志</div>
        <pre ref="logBoxRef" class="log-box">{{ liveLogs || '等待日志...' }}</pre>
      </div>
    </div>
  </el-drawer>
  </div>
</template>

<style scoped>
.pipeline-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.pipeline-filters {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 0;
  padding: 14px 18px;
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
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.main-card {
  border-radius: var(--op-radius-xl, 18px);
  border: none;
  background: transparent;
}

.main-card :deep(.el-card__body) {
  padding: 20px;
}
.page-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--op-border);
}
.toolbar-left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}
.toolbar-title-block {
  min-width: 0;
}
.toolbar-title {
  margin: 0;
  font-size: 20px;
  font-weight: 800;
}
.toolbar-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.toolbar-placeholder {
  font-size: 14px;
  color: var(--el-text-color-secondary);
}
.btn-icon {
  margin-right: 4px;
}
.deploy-target {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
}
.deploy-target-env {
  padding: 2px 8px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-regular);
}
.deploy-target-app {
  font-weight: 600;
  color: var(--el-text-color-primary);
}
.deploy-target-sep {
  color: var(--el-text-color-placeholder);
}
.running-hint {
  font-size: 13px;
  color: var(--el-color-warning);
}
.mono {
  font-family: ui-monospace, monospace;
  font-size: 13px;
  word-break: break-all;
}
.sub-line {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.jenkins-deploy-form :deep(.el-form-item) {
  margin-bottom: 18px;
}
.jenkins-ref-item :deep(.el-form-item__content) {
  display: flex;
  align-items: center;
  gap: 8px;
}
.jenkins-dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}
.build-id {
  color: var(--el-text-color-secondary);
}
.form-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.tag-row {
  display: flex;
  gap: 8px;
  width: 100%;
}
.run-table :deep(.el-table__header th) {
  background: var(--el-fill-color-light);
}
.pipeline-drawer :deep(.el-drawer__body) {
  padding: 0 20px 20px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.drawer-header {
  display: flex;
  align-items: center;
  gap: 10px;
}
.drawer-title {
  font-size: 16px;
  font-weight: 600;
}
.drawer-run-id {
  font-size: 13px;
  color: var(--el-text-color-secondary);
  font-family: ui-monospace, monospace;
}
.drawer-body {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  gap: 16px;
}
.run-summary {
  padding: 16px;
  border: 1px solid var(--op-border);
  border-radius: var(--op-radius-lg);
  background: var(--op-glass-bg);
  backdrop-filter: blur(12px);
}
.run-summary-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}
.run-app-name {
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}
.run-image {
  margin-top: 6px;
  font-size: 13px;
  color: var(--el-text-color-secondary);
}
.run-artifact {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-placeholder);
}
.run-summary-meta {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 12px 16px;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px dashed var(--el-border-color-lighter);
}
.meta-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.meta-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
.meta-value {
  font-size: 14px;
  color: var(--el-text-color-primary);
}
.run-summary-actions {
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px dashed var(--el-border-color-lighter);
}
.approval-actions {
  display: flex;
  gap: 10px;
}
.approval-comment {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: 8px;
  background: var(--el-color-warning-light-9);
  border: 1px solid #fde68a;
  font-size: 13px;
  color: #92400e;
}
.approval-pending-banner {
  padding: 12px 14px;
  border-radius: 8px;
  background: var(--el-color-warning-light-9);
  border: 1px solid #fde68a;
  color: #b45309;
  font-size: 13px;
}
.step-bar {
  display: flex;
  align-items: flex-start;
  gap: 4px;
  padding: 20px 16px 16px;
  border-radius: var(--op-radius-lg);
  background: var(--op-glass-bg);
  border: 1px solid var(--op-border);
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.5);
}
.step-bar-item {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: 0;
}
.step-bar-track {
  display: flex;
  align-items: center;
  width: 100%;
  height: 28px;
}
.step-bar-line {
  flex: 1;
  height: 2px;
  background: var(--el-border-color);
}
.step-bar-item.is-success .step-bar-line {
  background: var(--el-color-success);
}
.step-bar-item.is-process .step-bar-line--left {
  background: var(--el-color-success);
}
.step-bar-item.is-error .step-bar-line,
.step-bar-item.is-error .step-bar-line--left {
  background: var(--el-color-danger);
}
.step-bar-dot {
  flex-shrink: 0;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
  background: var(--el-bg-color);
  border: 2px solid var(--el-border-color);
  color: var(--el-text-color-secondary);
  z-index: 1;
}
.step-bar-item.is-success .step-bar-dot {
  border-color: var(--el-color-success);
  background: var(--el-color-success);
  color: #fff;
  box-shadow: 0 0 12px rgba(5, 150, 105, 0.35);
}
.step-bar-item.is-process .step-bar-dot {
  border-color: var(--op-orange);
  background: var(--op-surface);
  color: var(--op-orange);
  box-shadow: 0 0 12px var(--op-orange-glow);
}
.step-bar-item.is-error .step-bar-dot {
  border-color: var(--el-color-danger);
  background: var(--el-color-danger);
  color: #fff;
}
.step-dot-pulse {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--op-orange);
  animation: step-pulse 1.2s ease-in-out infinite;
}
@keyframes step-pulse {
  0%, 100% { transform: scale(0.85); opacity: 0.6; }
  50% { transform: scale(1.1); opacity: 1; }
}
.step-bar-label {
  margin-top: 10px;
  font-size: 12px;
  color: var(--el-text-color-regular);
  text-align: center;
  white-space: nowrap;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  padding: 0 4px;
}
.step-bar-item.is-success .step-bar-label {
  color: var(--el-color-success);
  font-weight: 600;
}
.step-bar-item.is-process .step-bar-label {
  color: var(--op-orange);
  font-weight: 600;
}
.step-bar-item.is-error .step-bar-label {
  color: var(--el-color-danger);
  font-weight: 500;
}
.log-section {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.log-section-header {
  font-size: 13px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  margin-bottom: 8px;
}
.log-box {
  flex: 1;
  min-height: 200px;
  background: #1e1e1e;
  color: #d4d4d4;
  padding: 12px 14px;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.55;
  overflow: auto;
  white-space: pre-wrap;
  word-break: break-all;
  margin: 0;
}
</style>
