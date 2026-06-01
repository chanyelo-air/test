<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { cmdbApi } from '@/api'
import { useAuthStore } from '@/stores/auth'

interface CredentialRow {
  id: number
  name: string
  cred_type: string
  username: string | null
  description: string | null
  created_at: string
}

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('credential:manage'))

const list = ref<CredentialRow[]>([])
const dialogVisible = ref(false)
const editing = ref<CredentialRow | null>(null)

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
const isGitHttp = computed(() => form.value.cred_type === 'git_http')

const CRED_TYPE_LABELS: Record<string, string> = {
  ssh_key: 'SSH 私钥',
  ssh_password: 'SSH 密码',
  cloud_aksk: '云 AK/SK',
  git_http: 'Git 账号密码',
}

async function load() {
  const { data } = await cmdbApi.credentials()
  list.value = data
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
      username: row.username || (row.cred_type === 'git_http' ? '' : 'root'),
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
  if (isGitHttp.value && !form.value.username.trim()) {
    ElMessage.warning('请填写 Git 用户名')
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

onMounted(load)
</script>

<template>
  <el-card>
    <div class="page-toolbar">
      <span class="page-toolbar-hint">私钥与云 AK/SK 均 AES 加密存储，接口不返回明文</span>
      <el-button v-if="canManage" type="primary" @click="openDialog()">添加凭证</el-button>
    </div>
    <el-table :data="list" stripe>
      <el-table-column prop="name" label="名称" />
      <el-table-column label="类型" width="120">
        <template #default="{ row }">{{ CRED_TYPE_LABELS[row.cred_type] || row.cred_type }}</template>
      </el-table-column>
      <el-table-column prop="username" label="用户名 / AccessKey" />
      <el-table-column label="云厂商" width="100">
        <template #default="{ row }">
          <span v-if="row.cred_type === 'cloud_aksk'">{{ row.description || '-' }}</span>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="创建时间" width="180" />
      <el-table-column v-if="canManage" label="操作" width="140" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDialog(row)">编辑</el-button>
          <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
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
          <el-option label="Git 账号密码" value="git_http" />
          <el-option label="云 AK/SK" value="cloud_aksk" />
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
          <el-input v-model="form.access_key" placeholder="AccessKey ID" />
        </el-form-item>
        <el-form-item label="SecretKey" :required="!editing">
          <el-input
            v-model="form.secret_key"
            type="password"
            show-password
            :placeholder="editing ? '留空表示不修改' : 'AccessKey Secret'"
          />
        </el-form-item>
      </template>
      <template v-else>
        <el-form-item :label="isGitHttp ? 'Git 用户名' : '用户名'" :required="isGitHttp">
          <el-input v-model="form.username" :placeholder="isGitHttp ? 'Git 登录用户名' : 'root'" />
        </el-form-item>
        <el-form-item v-if="isSshKey" label="私钥" :required="!editing">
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
        </el-form-item>
        <el-form-item v-else :label="isGitHttp ? 'Git 密码' : '密码'" :required="!editing">
          <el-input
            v-model="form.secret"
            type="password"
            show-password
            :placeholder="editing ? '留空表示不修改' : undefined"
          />
        </el-form-item>
        <el-form-item v-if="isSshKey" label="密钥口令">
          <el-input
            v-model="form.passphrase"
            type="password"
            show-password
            :placeholder="editing ? '留空表示不修改或清除口令' : '私钥有口令时填写（可选）'"
          />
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
        title="云 AK/SK 用于 CMDB 手动同步 ECS/CVM 实例，需具备只读云 API 权限"
      />
      <el-alert
        v-if="isGitHttp"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
        title="用于 HTTPS Git 仓库拉取代码，在「任务配置」中绑定到 Git 任务"
      />
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button v-if="isSshKey" @click="validateKey">测试密钥</el-button>
      <el-button type="primary" @click="save">{{ editing ? '保存' : '添加' }}</el-button>
    </template>
  </el-dialog>
</template>
