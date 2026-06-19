<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cmdbApi, type CredentialQueryParams } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useProjectStore } from '@/stores/project'
import CopyTextButton from '@/components/CopyTextButton.vue'
import { formatLocalDateTime } from '@/utils/datetime'

interface CredentialRow {
  id: number
  name: string
  cred_type: string
  username: string | null
  description: string | null
  created_at: string
}

const auth = useAuthStore()
const projectStore = useProjectStore()
const canManage = computed(() => auth.hasPermission('credential:manage'))

const COPYABLE_CRED_TYPES = new Set(['cloud_aksk', 'kubeconfig'])

function canCopyCredential(row: CredentialRow) {
  return COPYABLE_CRED_TYPES.has(row.cred_type)
}

const copyDialogVisible = ref(false)
const copySource = ref<CredentialRow | null>(null)
const copyTargetIds = ref<number[]>([])
const copying = ref(false)

const copyTargetOptions = computed(() =>
  projectStore.projects.filter((p) => p.id !== projectStore.currentProjectId),
)

const list = ref<CredentialRow[]>([])
const total = ref(0)
const loading = ref(false)
const advancedOpen = ref(false)
const dialogVisible = ref(false)
const editing = ref<CredentialRow | null>(null)

const filters = ref({
  keyword: '',
  cred_types: [] as string[],
  cloud_provider: '',
  bound: '' as '' | 'bound' | 'unbound',
  timeRange: null as [Date, Date] | null,
  page: 1,
  page_size: 20,
})

const CRED_TYPE_OPTIONS = [
  { value: 'ssh_key', label: 'SSH 私钥' },
  { value: 'ssh_password', label: 'SSH 密码' },
  { value: 'cloud_aksk', label: '云 AK/SK' },
  { value: 'kubeconfig', label: 'Kubeconfig' },
] as const

function buildQueryParams(): CredentialQueryParams {
  const params: CredentialQueryParams = {
    page: filters.value.page,
    page_size: filters.value.page_size,
    exclude_git: true,
  }
  const keyword = filters.value.keyword.trim()
  if (keyword) params.keyword = keyword
  if (filters.value.cred_types.length) params.cred_type = [...filters.value.cred_types]
  if (filters.value.cloud_provider) params.cloud_provider = filters.value.cloud_provider
  if (filters.value.bound) params.bound = filters.value.bound
  if (filters.value.timeRange?.[0]) params.start_time = filters.value.timeRange[0].toISOString()
  if (filters.value.timeRange?.[1]) params.end_time = filters.value.timeRange[1].toISOString()
  return params
}

const form = ref({
  name: '',
  cred_type: 'ssh_key',
  username: 'root',
  cloud_provider: 'aliyun',
  access_key: '',
  secret_key: '',
  secret: '',
  passphrase: '',
})

const isSshKey = computed(() => form.value.cred_type === 'ssh_key')
const isCloudAkSk = computed(() => form.value.cred_type === 'cloud_aksk')
const isKubeconfig = computed(() => form.value.cred_type === 'kubeconfig')

const CRED_TYPE_LABELS: Record<string, string> = {
  ssh_key: 'SSH 私钥',
  ssh_password: 'SSH 密码',
  cloud_aksk: '云 AK/SK',
  kubeconfig: 'Kubeconfig',
}

async function load() {
  loading.value = true
  try {
    const { data } = await cmdbApi.credentials(buildQueryParams())
    list.value = data.items
    total.value = data.total
  } finally {
    loading.value = false
  }
}

function search() {
  filters.value.page = 1
  void load()
}

function resetFilters() {
  filters.value = {
    keyword: '',
    cred_types: [],
    cloud_provider: '',
    bound: '',
    timeRange: null,
    page: 1,
    page_size: filters.value.page_size,
  }
  void load()
}

function onPageChange(page: number) {
  filters.value.page = page
  void load()
}

function resetForm() {
  form.value = {
    name: '',
    cred_type: 'ssh_key',
    username: 'root',
    cloud_provider: 'aliyun',
    access_key: '',
    secret_key: '',
    secret: '',
    passphrase: '',
  }
}

function openDialog(row?: CredentialRow) {
  editing.value = row || null
  if (row) {
    form.value = {
      name: row.name,
      cred_type: row.cred_type,
      username: row.username || 'root',
      cloud_provider: row.description || 'aliyun',
      access_key: row.cred_type === 'cloud_aksk' ? row.username || '' : '',
      secret_key: '',
      secret: '',
      passphrase: '',
    }
  } else {
    resetForm()
  }
  dialogVisible.value = true
}

async function validateKey() {
  if (!form.value.secret.trim()) {
    ElMessage.warning('请先填写私钥内容')
    return
  }
  try {
    const { data } = await cmdbApi.validateCredential({
      secret: form.value.secret,
      passphrase: form.value.passphrase || undefined,
    })
    ElMessage.success(`密钥有效：${data.key_type}`)
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '密钥校验失败')
  }
}

function buildSecretPayload(): string | undefined {
  if (isCloudAkSk.value) {
    if (!form.value.secret_key.trim()) {
      return undefined
    }
    return JSON.stringify({
      access_key: form.value.access_key.trim(),
      secret_key: form.value.secret_key.trim(),
      provider: form.value.cloud_provider,
    })
  }
  if (!form.value.secret.trim()) {
    return undefined
  }
  return form.value.secret
}

async function save() {
  if (!form.value.name.trim()) {
    ElMessage.warning('请填写凭证名称')
    return
  }
  if (isCloudAkSk.value) {
    if (!form.value.access_key.trim()) {
      ElMessage.warning('请填写 AccessKey')
      return
    }
    if (!editing.value && !form.value.secret_key.trim()) {
      ElMessage.warning('请填写 SecretKey')
      return
    }
  } else if (!editing.value && !form.value.secret.trim()) {
    ElMessage.warning('请填写密钥或密码')
    return
  }

  const payload: Record<string, unknown> = {
    name: form.value.name.trim(),
  }

  if (isCloudAkSk.value) {
    payload.username = form.value.access_key.trim()
    payload.description = form.value.cloud_provider
  } else {
    payload.username = form.value.username
  }

  const secret = buildSecretPayload()
  if (secret) {
    payload.secret = secret
  }

  if (form.value.passphrase) {
    payload.passphrase = form.value.passphrase
  }

  try {
    if (editing.value) {
      await cmdbApi.updateCredential(editing.value.id, payload)
      ElMessage.success('凭证已更新')
    } else {
      await cmdbApi.createCredential({
        ...payload,
        cred_type: form.value.cred_type,
        secret: secret!,
        passphrase: form.value.passphrase || undefined,
        description: isCloudAkSk.value ? form.value.cloud_provider : undefined,
      })
      ElMessage.success('凭证已加密保存')
    }
    dialogVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

function openCopyDialog(row: CredentialRow) {
  copySource.value = row
  copyTargetIds.value = []
  copyDialogVisible.value = true
}

async function confirmCopy() {
  if (!copySource.value || !copyTargetIds.value.length) {
    ElMessage.warning('请选择目标项目')
    return
  }
  copying.value = true
  try {
    const { data } = await cmdbApi.copyCredential(copySource.value.id, {
      target_project_ids: copyTargetIds.value,
    })
    const names = data.items.map((i) => `${i.project_name}→${i.name}`).join('、')
    ElMessage.success(`已复制到：${names}`)
    copyDialogVisible.value = false
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '复制失败')
  } finally {
    copying.value = false
  }
}

async function remove(row: CredentialRow) {
  await ElMessageBox.confirm(
    `确定删除凭证「${row.name}」？关联的主机与 Git 任务将自动解除绑定。`,
    '确认删除',
    { type: 'warning' },
  )
  try {
    const { data } = await cmdbApi.deleteCredential(row.id)
    ElMessage.success(data.message || '已删除')
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  }
}

onMounted(async () => {
  await projectStore.fetchProjects()
  await load()
})

watch(
  () => projectStore.currentProjectId,
  () => {
    filters.value.page = 1
    void load()
  },
)
</script>

<template>
  <el-card>
    <div class="page-toolbar">
      <span class="page-toolbar-hint">云 AK/SK、Git 账号可复制到其他项目；SSH 私钥/密码请在各项目单独维护</span>
      <el-button v-if="canManage" type="primary" @click="openDialog()">添加凭证</el-button>
    </div>

    <el-form :inline="true" class="filters" @submit.prevent="search">
      <el-form-item label="关键词">
        <el-input
          v-model="filters.keyword"
          clearable
          placeholder="名称 / 用户名 / AccessKey"
          style="width: 220px"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" native-type="submit">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
        <el-button link type="primary" @click="advancedOpen = !advancedOpen">
          {{ advancedOpen ? '收起高级搜索' : '高级搜索' }}
        </el-button>
      </el-form-item>
    </el-form>

    <el-form v-show="advancedOpen" :inline="true" class="filters filters-advanced">
      <el-form-item label="类型">
        <el-select
          v-model="filters.cred_types"
          multiple
          collapse-tags
          collapse-tags-tooltip
          clearable
          placeholder="全部"
          style="width: 220px"
        >
          <el-option
            v-for="opt in CRED_TYPE_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="云厂商">
        <el-select v-model="filters.cloud_provider" clearable placeholder="全部" style="width: 120px">
          <el-option label="阿里云" value="aliyun" />
          <el-option label="腾讯云" value="tencent" />
        </el-select>
      </el-form-item>
      <el-form-item label="绑定状态">
        <el-select v-model="filters.bound" clearable placeholder="全部" style="width: 120px">
          <el-option label="已绑定" value="bound" />
          <el-option label="未绑定" value="unbound" />
        </el-select>
      </el-form-item>
      <el-form-item label="创建时间">
        <el-date-picker
          v-model="filters.timeRange"
          type="datetimerange"
          range-separator="至"
          start-placeholder="开始"
          end-placeholder="结束"
          style="width: 360px"
        />
      </el-form-item>
    </el-form>

    <el-table v-loading="loading" :data="list" stripe>
      <el-table-column prop="name" label="名称" />
      <el-table-column label="类型" width="120">
        <template #default="{ row }">{{ CRED_TYPE_LABELS[row.cred_type] || row.cred_type }}</template>
      </el-table-column>
      <el-table-column label="用户名 / AccessKey" min-width="160">
        <template #default="{ row }">
          <span class="copyable-cell">
            <span>{{ row.username || '-' }}</span>
            <CopyTextButton v-if="row.username" :text="row.username" label="用户名" />
          </span>
        </template>
      </el-table-column>
      <el-table-column label="云厂商" width="100">
        <template #default="{ row }">
          <span v-if="row.cred_type === 'cloud_aksk'">{{ row.description || '-' }}</span>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="180">
        <template #default="{ row }">{{ formatLocalDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="260" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDialog(row)">编辑</el-button>
          <el-button
            v-if="canCopyCredential(row)"
            link
            type="primary"
            size="small"
            @click="openCopyDialog(row)"
          >
            复制到其他项目
          </el-button>
          <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <div class="pager">
      <el-pagination
        background
        layout="total, prev, pager, next"
        :total="total"
        :page-size="filters.page_size"
        :current-page="filters.page"
        @current-change="onPageChange"
      />
    </div>
  </el-card>

  <el-dialog v-model="dialogVisible" :title="editing ? '编辑凭证' : '添加凭证'" width="640px">
    <el-form :model="form" label-width="110px">
      <el-form-item label="名称" required>
        <el-input v-model="form.name" placeholder="如：生产环境阿里云 AK" />
      </el-form-item>
      <el-form-item label="类型" required>
          <el-select v-model="form.cred_type" :disabled="!!editing">
            <el-option label="SSH 私钥" value="ssh_key" />
            <el-option label="SSH 密码" value="ssh_password" />
            <el-option label="云 AK/SK" value="cloud_aksk" />
            <el-option label="Kubeconfig" value="kubeconfig" />
          </el-select>
      </el-form-item>
      <template v-if="isCloudAkSk">
        <el-form-item label="云厂商" required>
          <el-radio-group v-model="form.cloud_provider">
            <el-radio-button label="aliyun">阿里云</el-radio-button>
            <el-radio-button label="tencent">腾讯云</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="AccessKey" required>
          <div class="input-with-copy">
            <el-input v-model="form.access_key" placeholder="AccessKey ID" />
            <CopyTextButton :text="form.access_key" label="AccessKey" />
          </div>
        </el-form-item>
        <el-form-item label="SecretKey" :required="!editing">
          <div class="input-with-copy">
            <el-input
              v-model="form.secret_key"
              type="password"
              show-password
              :placeholder="editing ? '留空表示不修改' : 'AccessKey Secret'"
            />
            <CopyTextButton v-if="form.secret_key" :text="form.secret_key" label="SecretKey" />
          </div>
        </el-form-item>
      </template>
      <template v-else-if="isKubeconfig">
        <el-form-item label="Kubeconfig" :required="!editing">
          <div class="textarea-with-copy">
          <el-input
            v-model="form.secret"
            type="textarea"
            :rows="12"
            :placeholder="
              editing
                ? '留空表示不修改'
                : 'apiVersion: v1\nkind: Config\nclusters:\n- cluster:\n    server: https://...\n  name: ...\n...'
            "
          />
            <CopyTextButton v-if="form.secret" :text="form.secret" label="Kubeconfig" />
          </div>
        </el-form-item>
      </template>
      <template v-else>
        <el-form-item label="用户名" :required="false">
          <div class="input-with-copy">
            <el-input v-model="form.username" placeholder="root" />
            <CopyTextButton :text="form.username" label="用户名" />
          </div>
        </el-form-item>
        <el-form-item v-if="isSshKey" label="私钥" :required="!editing">
          <div class="textarea-with-copy">
          <el-input
            v-model="form.secret"
            type="textarea"
            :rows="8"
            :placeholder="
              editing
                ? '留空表示不修改'
                : '-----BEGIN OPENSSH PRIVATE KEY-----\n...\n-----END OPENSSH PRIVATE KEY-----'
            "
          />
            <CopyTextButton v-if="form.secret" :text="form.secret" label="私钥" />
          </div>
        </el-form-item>
        <el-form-item v-else label="密码" :required="!editing">
          <div class="input-with-copy">
            <el-input
              v-model="form.secret"
              type="password"
              show-password
              :placeholder="editing ? '留空表示不修改' : undefined"
            />
            <CopyTextButton v-if="form.secret" :text="form.secret" label="密码" />
          </div>
        </el-form-item>
        <el-form-item v-if="isSshKey" label="密钥口令">
          <div class="input-with-copy">
            <el-input
              v-model="form.passphrase"
              type="password"
              show-password
              :placeholder="editing ? '留空表示不修改或清除口令' : '私钥有口令时填写（可选）'"
            />
            <CopyTextButton v-if="form.passphrase" :text="form.passphrase" label="密钥口令" />
          </div>
        </el-form-item>
      </template>
      <el-alert
        v-if="isSshKey"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
        title="支持 id_rsa / id_ed25519 / OpenSSH 格式；不支持 .ppk，请用 puttygen 转换"
      />
      <el-alert
        v-if="isCloudAkSk"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
        title="云 AK/SK 用于全局配置中的云主机同步规则，需具备只读云 API 权限"
      />
      <el-alert
        v-if="isKubeconfig"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
        title="Kubeconfig 凭证内容为标准的 kubeconfig YAML 文件，用于 K8s 集群认证"
      />
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button v-if="isSshKey" @click="validateKey">测试密钥</el-button>
      <el-button type="primary" @click="save">{{ editing ? '保存' : '添加' }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="copyDialogVisible" title="复制凭证到其他项目" width="480px">
    <p v-if="copySource" class="copy-hint">
      将复制「<strong>{{ copySource.name }}</strong>」（{{ CRED_TYPE_LABELS[copySource.cred_type] }}）的加密密钥到所选项目。
    </p>
    <el-form label-width="90px">
      <el-form-item label="目标项目" required>
        <el-select v-model="copyTargetIds" multiple filterable placeholder="选择一个或多个项目" style="width: 100%">
          <el-option v-for="p in copyTargetOptions" :key="p.id" :label="p.name" :value="p.id" />
        </el-select>
        <div v-if="!copyTargetOptions.length" class="form-hint">没有其他可用项目</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="copyDialogVisible = false">取消</el-button>
      <el-button type="primary" :loading="copying" :disabled="!copyTargetIds.length" @click="confirmCopy">
        确认复制
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.copy-hint {
  margin: 0 0 16px;
  color: var(--el-text-color-secondary);
  font-size: 14px;
}

.form-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.copyable-cell {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
}

.input-with-copy {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
}

.input-with-copy .el-input {
  flex: 1;
}

.textarea-with-copy {
  width: 100%;
}

.textarea-with-copy .el-button {
  margin-top: 6px;
}

.filters {
  margin-bottom: 12px;
}

.filters-advanced {
  padding: 12px 12px 4px;
  margin-bottom: 16px;
  border: 1px solid var(--op-border);
  border-radius: var(--op-radius);
  background: var(--op-surface-muted);
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
