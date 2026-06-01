<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { registryApi, type ImageRegistry } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('registry:manage'))

const list = ref<ImageRegistry[]>([])
const dialogVisible = ref(false)
const editing = ref<ImageRegistry | null>(null)
const testingId = ref<number | null>(null)

const PROVIDER_LABELS: Record<string, string> = {
  harbor: 'Harbor',
  aliyun: '阿里云 ACR',
  tencent: '腾讯云 TCR',
}

const NAMESPACE_HINTS: Record<string, string> = {
  harbor: 'Harbor 项目名（Project），可选',
  aliyun: '命名空间，个人版实例搜索镜像时必填',
  tencent: '命名空间，部分实例搜索镜像时必填',
}

const form = ref({
  name: '',
  provider: 'harbor',
  registry_url: '',
  namespace: '',
  username: '',
  password: '',
  verify_ssl: true,
  description: '',
})

const isCloud = computed(() => form.value.provider === 'aliyun' || form.value.provider === 'tencent')

async function load() {
  const { data } = await registryApi.list()
  list.value = data
}

function resetForm() {
  form.value = {
    name: '',
    provider: 'harbor',
    registry_url: '',
    namespace: '',
    username: '',
    password: '',
    verify_ssl: true,
    description: '',
  }
}

function openDialog(row?: ImageRegistry) {
  editing.value = row || null
  if (row) {
    form.value = {
      name: row.name,
      provider: row.provider,
      registry_url: row.registry_url,
      namespace: row.namespace || '',
      username: row.username || '',
      password: '',
      verify_ssl: row.verify_ssl,
      description: row.description || '',
    }
  } else {
    resetForm()
  }
  dialogVisible.value = true
}

async function save() {
  if (!form.value.name.trim() || !form.value.registry_url.trim()) {
    ElMessage.warning('请填写名称和仓库地址')
    return
  }
  if (!form.value.username.trim()) {
    ElMessage.warning('请填写用户名')
    return
  }
  if (!editing.value && !form.value.password.trim()) {
    ElMessage.warning('请填写密码')
    return
  }

  const payload: Record<string, unknown> = {
    name: form.value.name,
    provider: form.value.provider,
    registry_url: form.value.registry_url,
    namespace: form.value.namespace || null,
    username: form.value.username,
    auth_type: 'password',
    verify_ssl: form.value.verify_ssl,
    description: form.value.description || null,
  }
  if (form.value.password.trim()) {
    payload.secret = form.value.password
  } else if (!editing.value) {
    ElMessage.warning('请填写密码')
    return
  }

  try {
    if (editing.value) {
      await registryApi.update(editing.value.id, payload)
      ElMessage.success('仓库密钥已更新')
    } else {
      await registryApi.create(payload)
      ElMessage.success('仓库密钥已添加')
    }
    dialogVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '保存失败')
  }
}

async function remove(row: ImageRegistry) {
  await ElMessageBox.confirm(`确定删除仓库密钥「${row.name}」？`, '确认', { type: 'warning' })
  await registryApi.delete(row.id)
  ElMessage.success('已删除')
  await load()
}

async function test(row: ImageRegistry) {
  testingId.value = row.id
  try {
    await registryApi.test(row.id)
    ElMessage.success('连接测试成功')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '连接失败')
  } finally {
    testingId.value = null
  }
}

onMounted(load)
</script>

<template>
  <el-card>
    <div class="page-toolbar">
      <span class="page-toolbar-hint">接入 Harbor、阿里云 ACR、腾讯云 TCR，供任务配置与发布流水线使用</span>
      <el-button v-if="canManage" type="primary" @click="openDialog()">添加仓库</el-button>
    </div>
    <el-table :data="list" stripe>
      <el-table-column prop="name" label="名称" min-width="120" />
      <el-table-column label="类型" width="120">
        <template #default="{ row }">{{ PROVIDER_LABELS[row.provider] || row.provider }}</template>
      </el-table-column>
      <el-table-column prop="registry_url" label="仓库地址" min-width="180" />
      <el-table-column prop="namespace" label="命名空间" width="120" show-overflow-tooltip />
      <el-table-column label="状态" width="80">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
            {{ row.is_active ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="180" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" :loading="testingId === row.id" @click="test(row)">
            测试
          </el-button>
          <el-button link type="primary" size="small" @click="openDialog(row)">编辑</el-button>
          <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-card>

  <el-dialog v-model="dialogVisible" :title="editing ? '编辑仓库密钥' : '添加仓库密钥'" width="560px">
    <el-form label-width="100px">
      <el-form-item label="名称" required>
        <el-input v-model="form.name" placeholder="如：生产 Harbor" />
      </el-form-item>
      <el-form-item label="类型" required>
        <el-radio-group v-model="form.provider" :disabled="!!editing">
          <el-radio-button label="harbor">Harbor</el-radio-button>
          <el-radio-button label="aliyun">阿里云</el-radio-button>
          <el-radio-button label="tencent">腾讯云</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <el-form-item label="仓库地址" required>
        <el-input
          v-model="form.registry_url"
          :placeholder="isCloud ? 'registry.cn-hangzhou.aliyuncs.com' : 'https://harbor.example.com'"
        />
      </el-form-item>
      <el-form-item label="命名空间">
        <el-input v-model="form.namespace" :placeholder="NAMESPACE_HINTS[form.provider]" />
      </el-form-item>
      <el-form-item label="用户名" required>
        <el-input
          v-model="form.username"
          :placeholder="isCloud ? '控制台获取的镜像仓库登录用户名' : 'Harbor 用户名'"
        />
      </el-form-item>
      <el-form-item :label="editing ? '密码' : '密码'" :required="!editing">
        <el-input
          v-model="form.password"
          type="password"
          show-password
          :placeholder="isCloud ? '控制台获取的镜像仓库登录密码，编辑时留空则不修改' : '编辑时留空则不修改'"
        />
      </el-form-item>
      <el-form-item label="校验 SSL">
        <el-switch v-model="form.verify_ssl" />
      </el-form-item>
      <el-form-item label="描述">
        <el-input v-model="form.description" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>
