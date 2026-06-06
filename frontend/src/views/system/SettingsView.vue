<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useEditionStore } from '@/stores/edition'
import ProjectConfigPanel from '@/components/ProjectConfigPanel.vue'
import PlatformLogoUpload from '@/components/PlatformLogoUpload.vue'
import PlatformEnvDefinitions from '@/components/PlatformEnvDefinitions.vue'
import CloudSyncRulesPanel from '@/components/CloudSyncRulesPanel.vue'
import { settingsApi, type CeleryStatus, type SystemSettingField, type SystemSettingGroup } from '@/api'
import { useEnvDefinitionsStore } from '@/stores/envDefinitions'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()
const edition = useEditionStore()
const envDefinitions = useEnvDefinitionsStore()
const loading = ref(false)
const saving = ref(false)
const testingLdap = ref(false)
const testingWebhook = ref(false)
const activeSection = ref('projects')
const groups = ref<SystemSettingGroup[]>([])
const form = ref<Record<string, string | boolean | number | null>>({})
const touchedSecrets = ref<Record<string, boolean>>({})
const celeryStatus = ref<CeleryStatus | null>(null)
const celeryStatusLoading = ref(false)
const applyingCelery = ref(false)

const canManage = computed(() => auth.hasPermission('settings:manage'))
const canViewProjects = computed(() => auth.hasPermission('settings:view') || auth.hasPermission('settings:manage'))

const SETTINGS_EDITION_MAP: Record<string, string> = {
  ldap: 'ldap',
  webhook: 'pipeline_approval',
  security: 'retention',
}

const navItems = computed(() => {
  const items: { key: string; title: string }[] = []
  if (canViewProjects.value) {
    items.push({ key: 'projects', title: '项目配置' })
  }
  for (const group of groups.value) {
    const feat = SETTINGS_EDITION_MAP[group.key]
    if (feat && !edition.hasFeature(feat)) continue
    items.push({ key: group.key, title: group.title })
  }
  return items
})

const activeGroup = computed(() => groups.value.find((g) => g.key === activeSection.value))

const sectionTitle = computed(() => {
  if (activeSection.value === 'projects') return '项目配置'
  return activeGroup.value?.title || '全局配置'
})

const SECTION_DESCRIPTIONS: Record<string, string> = {
  projects: '管理业务项目空间，顶栏「当前项目」切换后，CMDB、发布、作业等模块均按所选项目隔离。',
  platform: '配置平台名称、Logo、登录页文案等全局展示信息。留空项将使用环境变量或系统默认值。',
  env: '定义环境标识与显示名称，供「任务配置」与「发布流水线」下拉选择使用。',
  infra: '配置数据库与 Redis。Redis 保存后立即用于发布锁；数据库变更需重启后端。',
  celery:
    '配置 Broker、Worker 并发数、容器副本数；保存后点「应用 Celery 配置」重启/扩容（需 backend 挂载 docker.sock）。副本数 2 = 2 个 celery 容器。',
  security: '配置审计日志、会话录像保留天数及 Web 终端水印；保存后立即生效。',
  ldap: '配置 LDAP 登录，启用后用户可使用企业目录账号登录平台。',
  webhook: '配置发布审批 Webhook，需审批的发布触发后向企业微信、钉钉等推送验证码。',
  cmdb: '配置云主机自动同步间隔，并管理手动/自动同步规则（按顶栏当前项目隔离）。',
}

const sectionDesc = computed(() => SECTION_DESCRIPTIONS[activeSection.value] || '')

const isSettingsSection = computed(() => activeSection.value !== 'projects')

const SOURCE_LABELS: Record<string, string> = {
  db: '界面配置',
  file: '持久化文件',
  env: '环境变量',
  bootstrap: '持久化文件',
  default: '系统默认',
}

const WEBHOOK_TYPE_OPTIONS = [
  { label: '自动识别', value: 'auto' },
  { label: '企业微信', value: 'wecom' },
  { label: '钉钉', value: 'dingtalk' },
  { label: '通用 JSON', value: 'generic' },
]

const hasRestartFields = computed(() =>
  Boolean(activeGroup.value?.fields.some((f) => f.restart_required)),
)

function fieldsForSection(sectionKey: string): SystemSettingField[] {
  if (sectionKey === 'projects') return []
  const group = groups.value.find((g) => g.key === sectionKey)
  return group?.fields || []
}

function buildPayload(sectionKey: string = activeSection.value) {
  const fields = fieldsForSection(sectionKey)
  const values: Record<string, string | boolean | number | null> = {}
  for (const field of fields) {
    if (field.type === 'logo') continue
    values[field.key] = form.value[field.key]
    if (field.secret && field.masked && !touchedSecrets.value[field.key]) {
      delete values[field.key]
    }
  }
  return values
}

function sourceTag(field: SystemSettingField) {
  return SOURCE_LABELS[field.source] || field.source
}

function sourceTagType(field: SystemSettingField) {
  if (field.source === 'db') return 'success'
  if (field.source === 'env') return 'warning'
  return 'info'
}

function intFieldMin(field: SystemSettingField): number {
  switch (field.key) {
    case 'cloud_sync_auto_interval_minutes':
      return 5
    case 'host_probe_interval_minutes':
    case 'host_probe_timeout_seconds':
    case 'celery_worker_concurrency':
    case 'celery_worker_replicas':
      return 1
    case 'pipeline_approval_code_length':
      return 8
    default:
      return 0
  }
}

function intFieldMax(field: SystemSettingField): number | undefined {
  switch (field.key) {
    case 'cloud_sync_auto_interval_minutes':
    case 'host_probe_interval_minutes':
      return 1440
    case 'host_probe_timeout_seconds':
      return 30
    case 'terminal_idle_timeout_minutes':
      return 1440
    case 'terminal_max_sessions_per_user':
      return 100
    case 'pipeline_approval_code_length':
      return 12
    case 'celery_worker_concurrency':
      return 32
    case 'celery_worker_replicas':
      return 8
    default:
      return undefined
  }
}

async function applyCeleryConfig() {
  if (!canManage.value) return
  try {
    await ElMessageBox.confirm(
      '将按当前保存的配置重启 Celery 容器；若副本数>1 会尝试 docker compose scale。进行中的任务可能中断，是否继续？',
      '应用 Celery 配置',
      { type: 'warning' },
    )
  } catch {
    return
  }
  applyingCelery.value = true
  try {
    const { data: saved } = await settingsApi.update(buildPayload('celery'))
    groups.value = saved.groups
    const { data } = await settingsApi.applyCelery()
    if (data.ok) {
      ElMessage.success(data.message)
    } else {
      ElMessageBox.alert(data.message, '应用 Celery 配置', { type: 'warning' })
    }
    await loadCeleryStatus()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || e.response?.data?.message || '应用失败')
  } finally {
    applyingCelery.value = false
  }
}

async function loadCeleryStatus() {
  celeryStatusLoading.value = true
  try {
    const { data } = await settingsApi.getCeleryStatus()
    celeryStatus.value = data
  } catch (e: any) {
    celeryStatus.value = null
    ElMessage.error(e.response?.data?.detail || '获取 Celery 状态失败')
  } finally {
    celeryStatusLoading.value = false
  }
}

async function load() {
  loading.value = true
  try {
    const { data } = await settingsApi.get()
    groups.value = data.groups
    const next: Record<string, string | boolean | number | null> = {}
    for (const group of data.groups) {
      for (const field of group.fields) {
        if (field.type === 'bool') {
          next[field.key] = Boolean(field.value)
        } else if (field.type === 'int') {
          next[field.key] = field.value === null || field.value === '' ? 0 : Number(field.value)
        } else {
          next[field.key] = field.value ?? ''
        }
      }
    }
    form.value = next
    touchedSecrets.value = {}
    ensureActiveSection()
    if (activeSection.value === 'celery') {
      await loadCeleryStatus()
    }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '加载配置失败')
  } finally {
    loading.value = false
  }
}

function validateEnvDefinitionsPayload(): boolean {
  const raw = form.value.platform_env_definitions
  if (typeof raw !== 'string' || !raw.trim()) {
    ElMessage.warning('请至少保留一个环境定义')
    return false
  }
  try {
    const data = JSON.parse(raw)
    if (!Array.isArray(data) || !data.length) throw new Error('empty')
    const seen = new Set<string>()
    for (const item of data) {
      const code = String(item.code || '').trim().toLowerCase()
      const label = String(item.label || '').trim()
      if (!code || !/^[a-z][a-z0-9_-]{0,31}$/.test(code)) {
        ElMessage.warning('环境标识无效，请使用小写字母开头')
        return false
      }
      if (!label) {
        ElMessage.warning(`请填写环境「${code}」的显示名称`)
        return false
      }
      if (seen.has(code)) {
        ElMessage.warning(`环境标识「${code}」重复`)
        return false
      }
      seen.add(code)
    }
    return true
  } catch {
    ElMessage.warning('环境定义格式无效')
    return false
  }
}

async function save() {
  if (!activeGroup.value) return
  if (activeSection.value === 'env' && !validateEnvDefinitionsPayload()) {
    return
  }
  saving.value = true
  try {
    const sectionKey = activeSection.value
    const { data } = await settingsApi.update(buildPayload(sectionKey))
    groups.value = data.groups
    ElMessage.success(hasRestartFields.value ? '已保存，部分配置需重启后端生效' : '已保存')
    await load()
    if (sectionKey === 'platform' || sectionKey === 'security') {
      await branding.load()
    }
    if (sectionKey === 'env') {
      await envDefinitions.load()
    }
    if (sectionKey === 'celery') {
      await loadCeleryStatus()
    }
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

async function testLdap() {
  testingLdap.value = true
  try {
    const { data } = await settingsApi.testLdap(buildPayload('ldap'))
    ElMessage.success(data.message)
  } catch (e: any) {
    const detail = e.response?.data?.detail
    if (typeof detail === 'string' && detail.includes('\n')) {
      ElMessageBox.alert(detail, 'LDAP 测试失败', { type: 'error' })
    } else {
      ElMessage.error(detail || 'LDAP 测试失败')
    }
  } finally {
    testingLdap.value = false
  }
}

async function testWebhook() {
  testingWebhook.value = true
  try {
    const { data } = await settingsApi.testWebhook(buildPayload('webhook'))
    ElMessage.success(data.message)
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || 'Webhook 测试失败')
  } finally {
    testingWebhook.value = false
  }
}

function onSecretInput(key: string) {
  touchedSecrets.value[key] = true
}

function selectSection(key: string) {
  activeSection.value = key
  router.replace({ path: route.path, query: { tab: key } })
}

function ensureActiveSection() {
  const tab = typeof route.query.tab === 'string' ? route.query.tab : ''
  const keys = navItems.value.map((item) => item.key)
  if (tab && keys.includes(tab)) {
    activeSection.value = tab
    return
  }
  if (keys.includes(activeSection.value)) return
  activeSection.value = keys[0] || 'projects'
}

watch(
  () => route.query.tab,
  () => ensureActiveSection(),
)

watch(activeSection, (key) => {
  if (key === 'celery') void loadCeleryStatus()
})

onMounted(async () => {
  await edition.load()
  await load()
})
</script>

<template>
  <el-card v-loading="loading" class="settings-page">
    <div class="settings-layout">
      <aside class="settings-sidebar">
        <div class="sidebar-title">全局配置</div>
        <nav class="settings-nav">
          <button
            v-for="item in navItems"
            :key="item.key"
            type="button"
            class="nav-item"
            :class="{ active: activeSection === item.key }"
            @click="selectSection(item.key)"
          >
            {{ item.title }}
          </button>
        </nav>
      </aside>

      <section class="settings-content">
        <div class="content-header">
          <div>
            <h3 class="content-title">{{ sectionTitle }}</h3>
            <p v-if="sectionDesc" class="content-desc">{{ sectionDesc }}</p>
          </div>
          <template v-if="isSettingsSection && canManage">
            <el-button
              v-if="activeSection === 'celery'"
              :loading="applyingCelery"
              style="margin-right: 8px"
              @click="applyCeleryConfig"
            >
              应用 Celery 配置
            </el-button>
            <el-button :loading="saving" type="primary" @click="save">保存</el-button>
          </template>
        </div>

        <el-alert
          v-if="isSettingsSection && hasRestartFields && activeSection === 'infra'"
          type="info"
          :closable="false"
          title="数据库连接变更需重启后端服务后生效"
          style="margin-bottom: 16px"
        />

        <el-alert
          v-if="isSettingsSection && hasRestartFields && activeSection === 'celery'"
          type="info"
          :closable="false"
          title="Celery Broker / Result Backend 变更需重启 backend 与 celery 容器后生效"
          style="margin-bottom: 16px"
        />

        <ProjectConfigPanel v-if="activeSection === 'projects'" />

        <el-form v-else-if="activeGroup" label-width="160px" class="settings-form">
          <el-card
            v-if="activeGroup.key === 'celery'"
            v-loading="celeryStatusLoading"
            shadow="never"
            class="celery-status-card"
          >
            <template #header>
              <div class="celery-status-header">
                <span>运行状态</span>
                <el-button size="small" @click="loadCeleryStatus">刷新</el-button>
              </div>
            </template>
            <p v-if="celeryStatus" class="celery-summary">{{ celeryStatus.summary }}</p>
            <el-descriptions v-if="celeryStatus" :column="2" border size="small">
              <el-descriptions-item label="启用 Celery">
                <el-tag :type="celeryStatus.enabled ? 'success' : 'info'" size="small">
                  {{ celeryStatus.enabled ? '是' : '否' }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="本地回退">
                <el-tag :type="celeryStatus.fallback_local_enabled ? 'warning' : 'info'" size="small">
                  {{ celeryStatus.fallback_local_enabled ? '已开启' : '已关闭' }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="Redis">
                {{ celeryStatus.redis_configured ? '已配置' : '未配置' }}
              </el-descriptions-item>
              <el-descriptions-item label="Broker">
                {{ celeryStatus.broker_reachable ? '可达' : '不可达' }}
              </el-descriptions-item>
              <el-descriptions-item label="配置并发">
                {{ celeryStatus.worker_concurrency }} / 容器
              </el-descriptions-item>
              <el-descriptions-item label="配置副本">
                {{ celeryStatus.worker_replicas }} 个容器
              </el-descriptions-item>
              <el-descriptions-item label="实际运行容器">
                <el-tag
                  :type="
                    (celeryStatus.running_container_count ?? 0) >= celeryStatus.worker_replicas
                      ? 'success'
                      : 'warning'
                  "
                  size="small"
                >
                  {{ celeryStatus.running_container_count ?? 0 }} / {{ celeryStatus.worker_replicas }}
                </el-tag>
              </el-descriptions-item>
              <el-descriptions-item label="Docker" :span="2">
                <span v-if="celeryStatus.deploy_diagnostics?.docker_usable">socket 可用</span>
                <span v-else class="text-warn">socket 不可用 — 无法自动扩容</span>
                <span v-if="celeryStatus.deploy_diagnostics?.compose_cli">
                  · {{ celeryStatus.deploy_diagnostics.compose_cli }}
                </span>
                <span
                  v-else-if="celeryStatus.deploy_diagnostics?.compose_cli_available === false"
                  class="text-warn"
                >
                  · 无 compose CLI，需重建 backend 镜像
                </span>
                <span v-if="celeryStatus.deploy_diagnostics?.compose_project_dir">
                  · 目录 {{ celeryStatus.deploy_diagnostics.compose_project_dir }}
                </span>
                <span
                  v-if="celeryStatus.deploy_diagnostics?.compose_project_dir_exists === false"
                  class="text-warn"
                >
                  · 未配置 CELERY_DEPLOY_HOST_DIR（须与宿主机绝对路径一致）
                </span>
                <span v-if="celeryStatus.deploy_diagnostics?.compose_env_exists === false" class="text-warn">
                  · 缺少 .env
                </span>
              </el-descriptions-item>
              <el-descriptions-item
                v-if="celeryStatus.deploy_diagnostics?.containers?.length"
                label="容器列表"
                :span="2"
              >
                <span
                  v-for="c in celeryStatus.deploy_diagnostics.containers"
                  :key="c.id"
                  class="worker-chip"
                >
                  {{ c.name }} ({{ c.status }})
                </span>
              </el-descriptions-item>
              <el-descriptions-item label="Worker 进程" :span="2">
                <template v-if="celeryStatus.worker_online">
                  在线 {{ celeryStatus.worker_process_count }} 个
                  <span v-for="w in celeryStatus.workers" :key="w.name" class="worker-chip">{{ w.name }}</span>
                </template>
                <span v-else>未响应</span>
              </el-descriptions-item>
            </el-descriptions>
          </el-card>

          <template v-for="field in activeGroup.fields" :key="field.key">
            <el-form-item v-if="field.type === 'logo' && edition.hasFeature('branding')" :label="field.label">
              <PlatformLogoUpload v-model="form[field.key]" :disabled="!canManage" />
              <div v-if="field.hint" class="form-hint">{{ field.hint }}</div>
            </el-form-item>
            <el-form-item v-else-if="field.type === 'env_definitions'" :label="field.label">
              <PlatformEnvDefinitions
                v-model="form[field.key]"
                :disabled="!canManage"
              />
              <div v-if="field.hint" class="form-hint">{{ field.hint }}</div>
            </el-form-item>
            <el-form-item v-else :label="field.label">
              <div class="field-row">
                <template v-if="field.type === 'bool'">
                  <el-switch v-model="form[field.key]" :disabled="!canManage" />
                </template>
                <template v-else-if="field.type === 'int'">
                  <el-input-number
                    v-model="form[field.key]"
                    :disabled="!canManage"
                    :min="intFieldMin(field)"
                    :max="intFieldMax(field)"
                  />
                </template>
                <template v-else-if="field.type === 'select'">
                  <el-select v-model="form[field.key]" :disabled="!canManage" style="width: 100%">
                    <el-option
                      v-for="opt in WEBHOOK_TYPE_OPTIONS"
                      :key="opt.value"
                      :label="opt.label"
                      :value="opt.value"
                    />
                  </el-select>
                </template>
                <template v-else-if="field.secret">
                  <el-input
                    v-model="form[field.key]"
                    type="password"
                    show-password
                    :disabled="!canManage"
                    :placeholder="field.placeholder || '留空表示不修改'"
                    @input="onSecretInput(field.key)"
                  />
                </template>
                <template v-else>
                  <el-input
                    v-model="form[field.key]"
                    :disabled="!canManage"
                    :placeholder="field.placeholder"
                    clearable
                  />
                </template>
                <el-tag size="small" :type="sourceTagType(field)">{{ sourceTag(field) }}</el-tag>
                <el-tag v-if="field.restart_required" size="small" type="warning">需重启</el-tag>
              </div>
              <div v-if="field.hint" class="form-hint">{{ field.hint }}</div>
            </el-form-item>
          </template>

          <el-form-item v-if="activeGroup.key === 'ldap' && canManage">
            <el-button :loading="testingLdap" @click="testLdap">测试 LDAP 连接</el-button>
          </el-form-item>
          <el-form-item v-if="activeGroup.key === 'webhook' && canManage">
            <el-button :loading="testingWebhook" @click="testWebhook">测试 Webhook</el-button>
          </el-form-item>
        </el-form>

        <CloudSyncRulesPanel v-if="activeGroup?.key === 'cmdb'" :disabled="!canManage" />
      </section>
    </div>
  </el-card>
</template>

<style scoped>
.settings-page :deep(.el-card__body) {
  padding: 0;
}

.settings-layout {
  display: flex;
  min-height: 560px;
}

.settings-sidebar {
  width: 200px;
  flex-shrink: 0;
  border-right: 1px solid var(--op-border);
  background: #f8fafc;
  padding: 16px 0;
}

.sidebar-title {
  padding: 0 20px 12px;
  font-size: 13px;
  font-weight: 600;
  color: var(--op-text-secondary);
  letter-spacing: 0.02em;
}

.settings-nav {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 0 8px;
}

.nav-item {
  display: block;
  width: 100%;
  padding: 10px 12px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--op-text);
  font-size: 14px;
  text-align: left;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}

.nav-item:hover {
  background: #eef2f7;
}

.nav-item.active {
  background: #eff6ff;
  color: var(--el-color-primary);
  font-weight: 600;
}

.settings-content {
  flex: 1;
  min-width: 0;
  padding: 20px 24px 24px;
}

.content-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 20px;
}

.content-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--op-text);
}

.content-desc {
  margin: 8px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 13px;
  line-height: 1.5;
  max-width: 640px;
}

.settings-form {
  max-width: 760px;
}

.field-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}

.field-row > :first-child {
  flex: 1;
}

.form-hint {
  margin-top: 4px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.celery-status-card {
  margin-bottom: 20px;
  max-width: 760px;
}

.celery-status-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.celery-summary {
  margin: 0 0 12px;
  color: var(--el-text-color-regular);
  font-size: 13px;
  line-height: 1.5;
}

.worker-chip {
  display: inline-block;
  margin-left: 8px;
  padding: 0 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  background: var(--el-fill-color-light);
  border-radius: 4px;
}

.text-warn {
  color: var(--el-color-warning);
}
</style>
