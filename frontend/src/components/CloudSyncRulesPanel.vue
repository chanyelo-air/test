<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cmdbApi, type CloudSyncRule, type CloudSyncRulePayload, type CredentialSpec } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useProjectStore } from '@/stores/project'
import { formatLocalDateTime } from '@/utils/datetime'

const props = defineProps<{ disabled?: boolean }>()

const auth = useAuthStore()
const projectStore = useProjectStore()
const canManage = computed(() => auth.hasPermission('cmdb:manage') && !props.disabled)

const loading = ref(false)
const rules = ref<CloudSyncRule[]>([])
const treeNodes = ref<{ id: number; label: string }[]>([])
const credentials = ref<any[]>([])
const cloudRegions = ref<{ aliyun: string[]; tencent: string[] }>({ aliyun: [], tencent: [] })

const ruleDialogVisible = ref(false)
const editingRule = ref<CloudSyncRule | null>(null)
const ruleSaving = ref(false)
const ruleRunningId = ref<number | null>(null)

const ruleForm = ref<CloudSyncRulePayload>({
  name: '',
  provider: 'aliyun',
  credential_id: 0,
  region: '',
  node_id: 0,
  sync_mode: 'manual',
  is_enabled: true,
  exclude_name_patterns: [],
  exclude_ip_patterns: [],
})
const excludeNameText = ref('')
const excludeIpText = ref('')

const PROVIDER_LABELS: Record<string, string> = {
  aliyun: '阿里云',
  tencent: '腾讯云',
}

const SYNC_MODE_LABELS: Record<string, string> = {
  manual: '手动',
  auto: '自动',
}

const SYNC_STATUS_LABELS: Record<string, string> = {
  success: '成功',
  partial: '部分成功',
  failed: '失败',
}

const ruleCloudCredentials = computed(() =>
  credentials.value.filter(
    (c) => c.cred_type === 'cloud_aksk' && (!c.description || c.description === ruleForm.value.provider),
  ),
)

const ruleRegionOptions = computed(() =>
  ruleForm.value.provider === 'aliyun' ? cloudRegions.value.aliyun : cloudRegions.value.tencent,
)

function patternsToText(patterns?: string[]) {
  return (patterns || []).join('\n')
}

function patternsFromText(text: string) {
  return text.split(/[\n,;]+/).map((item) => item.trim()).filter(Boolean)
}

function filterSummary(rule: CloudSyncRule) {
  const names = rule.exclude_name_patterns?.length || 0
  const ips = rule.exclude_ip_patterns?.length || 0
  if (!names && !ips) return '-'
  const parts: string[] = []
  if (names) parts.push(`名称 ${names}`)
  if (ips) parts.push(`IP ${ips}`)
  return parts.join(' · ')
}

async function loadResources() {
  const [nodeRes, credRes, regionRes] = await Promise.all([
    cmdbApi.nodeOptions(),
    projectStore.currentProjectId
      ? cmdbApi.credentialsAll({ cred_type: ['cloud_aksk'] })
      : Promise.resolve({ data: { items: [] as CredentialSpec[], total: 0 } }),
    cmdbApi.cloudRegions(),
  ])
  treeNodes.value = (nodeRes.data || []).map((n) => ({ id: n.id, label: n.label }))
  credentials.value = credRes.data.items || []
  cloudRegions.value = regionRes.data
}

async function loadRules() {
  if (!projectStore.currentProjectId) {
    rules.value = []
    return
  }
  loading.value = true
  try {
    const { data } = await cmdbApi.cloudSyncRules()
    rules.value = data
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '加载同步规则失败')
  } finally {
    loading.value = false
  }
}

async function reload() {
  await loadResources()
  await loadRules()
}

function openRuleDialog(rule?: CloudSyncRule) {
  if (!treeNodes.value.length) {
    ElMessage.warning('暂无可用 CMDB 分组，请先在各项目资产目录中创建')
    return
  }
  if (rule) {
    editingRule.value = rule
    ruleForm.value = {
      name: rule.name,
      provider: rule.provider,
      credential_id: rule.credential_id,
      region: rule.region,
      node_id: rule.node_id,
      sync_mode: rule.sync_mode,
      is_enabled: rule.is_enabled,
      exclude_name_patterns: rule.exclude_name_patterns || [],
      exclude_ip_patterns: rule.exclude_ip_patterns || [],
    }
    excludeNameText.value = patternsToText(rule.exclude_name_patterns)
    excludeIpText.value = patternsToText(rule.exclude_ip_patterns)
  } else {
    editingRule.value = null
    ruleForm.value = {
      name: '',
      provider: 'aliyun',
      credential_id: ruleCloudCredentials.value[0]?.id ?? 0,
      region: ruleRegionOptions.value[0] || '',
      node_id: treeNodes.value[0]?.id ?? 0,
      sync_mode: 'manual',
      is_enabled: true,
      exclude_name_patterns: [],
      exclude_ip_patterns: [],
    }
    excludeNameText.value = ''
    excludeIpText.value = ''
  }
  ruleDialogVisible.value = true
}

function onRuleProviderChange() {
  ruleForm.value.credential_id = ruleCloudCredentials.value[0]?.id ?? 0
  ruleForm.value.region = ruleRegionOptions.value[0] || ''
}

async function saveRule() {
  if (!ruleForm.value.name.trim()) {
    ElMessage.warning('请填写规则名称')
    return
  }
  if (!ruleForm.value.node_id || !ruleForm.value.credential_id || !ruleForm.value.region) {
    ElMessage.warning('请选择目标分组、云凭证和区域')
    return
  }
  ruleSaving.value = true
  try {
    const payload: CloudSyncRulePayload = {
      ...ruleForm.value,
      exclude_name_patterns: patternsFromText(excludeNameText.value),
      exclude_ip_patterns: patternsFromText(excludeIpText.value),
    }
    if (editingRule.value) {
      await cmdbApi.updateCloudSyncRule(editingRule.value.id, payload)
      ElMessage.success('规则已更新')
    } else {
      await cmdbApi.createCloudSyncRule(payload)
      ElMessage.success('规则已创建')
    }
    ruleDialogVisible.value = false
    await loadRules()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  } finally {
    ruleSaving.value = false
  }
}

async function deleteRule(rule: CloudSyncRule) {
  try {
    await ElMessageBox.confirm(`确认删除同步规则「${rule.name}」？`, '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    await cmdbApi.deleteCloudSyncRule(rule.id)
    ElMessage.success('已删除')
    await loadRules()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

async function runRule(rule: CloudSyncRule) {
  ruleRunningId.value = rule.id
  try {
    const { data } = await cmdbApi.runCloudSyncRule(rule.id)
    const skipHint = data.skipped ? `，排除 ${data.skipped}` : ''
    const errHint = data.errors.length ? `，${data.errors.length} 条跳过/失败` : ''
    ElMessage.success(`同步完成：新增 ${data.created}，更新 ${data.updated}，共拉取 ${data.total_fetched}${skipHint}${errHint}`)
    if (data.errors.length) {
      ElMessageBox.alert(data.errors.slice(0, 10).join('\n'), '同步详情', { type: 'warning' })
    }
    await loadRules()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '同步失败')
  } finally {
    ruleRunningId.value = null
  }
}

function formatSyncTime(value?: string) {
  return formatLocalDateTime(value)
}

watch(
  () => projectStore.currentProjectId,
  () => {
    void reload()
  },
)

onMounted(() => {
  void reload()
})
</script>

<template>
  <div class="cloud-sync-rules">
    <div class="panel-header">
      <div>
        <h4 class="panel-title">同步规则</h4>
        <p class="panel-desc">
          同步规则按顶栏所选项目保存（云凭证取自该项目）。目标分组可选<strong>全部项目</strong>下的 CMDB 目录，同步主机写入对应分组。
        </p>
      </div>
      <el-button v-if="canManage" type="primary" :disabled="!projectStore.currentProjectId" @click="openRuleDialog()">
        新建规则
      </el-button>
    </div>

    <el-alert
      v-if="!projectStore.currentProjectId"
      type="warning"
      :closable="false"
      title="请先在顶栏选择项目，再配置同步规则"
      style="margin-bottom: 12px"
    />

    <el-table v-loading="loading" :data="rules" stripe style="width: 100%">
      <el-table-column prop="name" label="名称" min-width="120" />
      <el-table-column label="类型" width="72">
        <template #default="{ row }">{{ SYNC_MODE_LABELS[row.sync_mode] || row.sync_mode }}</template>
      </el-table-column>
      <el-table-column label="云厂商" width="88">
        <template #default="{ row }">{{ PROVIDER_LABELS[row.provider] || row.provider }}</template>
      </el-table-column>
      <el-table-column prop="region" label="区域" width="120" />
      <el-table-column prop="node_name" label="目标分组" min-width="120" />
      <el-table-column label="排除规则" min-width="110">
        <template #default="{ row }">{{ filterSummary(row) }}</template>
      </el-table-column>
      <el-table-column label="启用" width="72">
        <template #default="{ row }">
          <el-tag v-if="row.sync_mode === 'auto'" :type="row.is_enabled ? 'success' : 'info'" size="small">
            {{ row.is_enabled ? '是' : '否' }}
          </el-tag>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column label="最近同步" min-width="180">
        <template #default="{ row }">
          <div>{{ formatSyncTime(row.last_sync_at) }}</div>
          <div v-if="row.last_sync_status" class="form-hint">
            {{ SYNC_STATUS_LABELS[row.last_sync_status] || row.last_sync_status }}
            <span v-if="row.last_sync_message"> · {{ row.last_sync_message }}</span>
          </div>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="160" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" :loading="ruleRunningId === row.id" @click="runRule(row)">
            立即同步
          </el-button>
          <el-button link type="primary" @click="openRuleDialog(row)">编辑</el-button>
          <el-button link type="danger" @click="deleteRule(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-dialog
      v-model="ruleDialogVisible"
      :title="editingRule ? '编辑同步规则' : '新建同步规则'"
      width="520px"
      @closed="editingRule = null"
    >
      <el-form label-width="96px">
        <el-form-item label="规则名称" required>
          <el-input v-model="ruleForm.name" placeholder="如：生产阿里云 ECS" />
        </el-form-item>
        <el-form-item label="同步类型" required>
          <el-radio-group v-model="ruleForm.sync_mode">
            <el-radio-button label="manual">手动</el-radio-button>
            <el-radio-button label="auto">自动</el-radio-button>
          </el-radio-group>
          <div class="form-hint">手动：点击「立即同步」执行；自动：按上方间隔定时执行</div>
        </el-form-item>
        <el-form-item v-if="ruleForm.sync_mode === 'auto'" label="启用">
          <el-switch v-model="ruleForm.is_enabled" />
        </el-form-item>
        <el-form-item label="目标分组" required>
          <el-select
            v-model="ruleForm.node_id"
            filterable
            placeholder="选择同步到哪个分组（可搜索项目名/目录名）"
            style="width: 100%"
          >
            <el-option v-for="n in treeNodes" :key="n.id" :label="n.label" :value="n.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="云厂商" required>
          <el-radio-group v-model="ruleForm.provider" @change="onRuleProviderChange">
            <el-radio-button label="aliyun">阿里云</el-radio-button>
            <el-radio-button label="tencent">腾讯云</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="云凭证" required>
          <el-select v-model="ruleForm.credential_id" placeholder="选择云 AK/SK" style="width: 100%">
            <el-option v-for="c in ruleCloudCredentials" :key="c.id" :label="c.name" :value="c.id" />
          </el-select>
          <div v-if="!ruleCloudCredentials.length" class="form-hint">
            请先在「密钥中心 → 凭证管理」添加对应厂商的云 AK/SK
          </div>
        </el-form-item>
        <el-form-item label="区域" required>
          <el-select v-model="ruleForm.region" filterable allow-create placeholder="选择或输入区域" style="width: 100%">
            <el-option v-for="r in ruleRegionOptions" :key="r" :label="r" :value="r" />
          </el-select>
        </el-form-item>
        <el-form-item label="排除名称">
          <el-input
            v-model="excludeNameText"
            type="textarea"
            :rows="3"
            placeholder="每行一条，支持 * 通配；匹配到的实例名称不会同步"
          />
        </el-form-item>
        <el-form-item label="排除 IP">
          <el-input
            v-model="excludeIpText"
            type="textarea"
            :rows="3"
            placeholder="每行一条，支持 * 通配；匹配内网 IP、公网 IP 或连接地址"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="ruleDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="ruleSaving" @click="saveRule">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.cloud-sync-rules {
  margin-top: 28px;
  padding-top: 24px;
  border-top: 1px solid var(--op-border);
  max-width: 960px;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
  margin-bottom: 16px;
}

.panel-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.panel-desc {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--el-text-color-secondary);
  line-height: 1.5;
  max-width: 640px;
}

.form-hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
