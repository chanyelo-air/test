<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Search } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { rbacApi, type RbacRole, type RbacUser } from '@/api'
import { formatLocalDateTime } from '@/utils/datetime'

const auth = useAuthStore()
const users = ref<RbacUser[]>([])
const roles = ref<RbacRole[]>([])
const loading = ref(false)
const dialogVisible = ref(false)
const editingUser = ref<RbacUser | null>(null)

const filters = ref({
  keyword: '',
  roleId: null as number | null,
  status: '' as '' | 'active' | 'inactive',
})

const form = ref({
  username: '',
  password: '',
  display_name: '',
  email: '',
  is_active: true,
  role_ids: [] as number[],
})

const canManage = computed(() => auth.hasPermission('user:manage'))

const isLocalUser = computed(
  () => !editingUser.value || editingUser.value.auth_source === 'local',
)

const editingIsSuperuser = computed(() => !!editingUser.value?.is_superuser)

const stats = computed(() => ({
  total: users.value.length,
  active: users.value.filter((u) => u.is_active).length,
  inactive: users.value.filter((u) => !u.is_active).length,
}))

const filteredUsers = computed(() => {
  const kw = filters.value.keyword.trim().toLowerCase()
  return users.value.filter((u) => {
    if (filters.value.status === 'active' && !u.is_active) return false
    if (filters.value.status === 'inactive' && u.is_active) return false
    if (filters.value.roleId && !u.roles.some((r) => r.id === filters.value.roleId)) return false
    if (!kw) return true
    const text = `${u.username} ${u.display_name || ''} ${u.email || ''}`.toLowerCase()
    return text.includes(kw)
  })
})

function formatTime(value?: string) {
  return formatLocalDateTime(value)
}

function authSourceLabel(source: string) {
  return source === 'ldap' ? 'LDAP' : '本地'
}

async function load() {
  loading.value = true
  try {
    const [u, r] = await Promise.all([rbacApi.users(), rbacApi.roles()])
    users.value = u.data
    roles.value = r.data
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载用户失败')
  } finally {
    loading.value = false
  }
}

function resetFilters() {
  filters.value = { keyword: '', roleId: null, status: '' }
}

function openDialog(user?: RbacUser) {
  editingUser.value = user || null
  form.value = user
    ? {
        username: user.username,
        password: '',
        display_name: user.display_name || '',
        email: user.email || '',
        is_active: user.is_active,
        role_ids: user.roles.map((r) => r.id),
      }
    : {
        username: '',
        password: '',
        display_name: '',
        email: '',
        is_active: true,
        role_ids: [],
      }
  dialogVisible.value = true
}

function canDeleteUser(user: RbacUser) {
  if (user.is_superuser) return false
  if (user.id === auth.user?.id) return false
  return true
}

async function removeUser(user: RbacUser) {
  try {
    await ElMessageBox.confirm(
      `确定删除用户「${user.username}」？删除后不可恢复。`,
      '删除用户',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
    await rbacApi.deleteUser(user.id)
    ElMessage.success('用户已删除')
    await load()
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

function validatePassword(password: string): string | null {
  if (password.length < 8) return '密码至少 8 位'
  if (password.length > 128) return '密码不能超过 128 位'
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return '密码须同时包含字母和数字'
  }
  return null
}

async function save() {
  if (!form.value.username.trim()) {
    ElMessage.warning('请填写用户名')
    return
  }
  if (!editingUser.value) {
    const pwdErr = validatePassword(form.value.password)
    if (pwdErr) {
      ElMessage.warning(pwdErr)
      return
    }
  }
  if (editingUser.value && form.value.password) {
    const pwdErr = validatePassword(form.value.password)
    if (pwdErr) {
      ElMessage.warning(pwdErr)
      return
    }
  }
  if (editingUser.value && form.value.password && editingUser.value.auth_source !== 'local') {
    ElMessage.warning('LDAP 用户请在目录服务中修改密码，本系统不支持重置')
    return
  }
  const payload: Record<string, unknown> = {
    display_name: form.value.display_name || null,
    email: form.value.email || null,
    is_active: form.value.is_active,
    role_ids: form.value.role_ids,
  }
  try {
    if (editingUser.value) {
      if (form.value.password) payload.password = form.value.password
      await rbacApi.updateUser(editingUser.value.id, payload)
      ElMessage.success('用户已更新')
    } else {
      await rbacApi.createUser({
        ...payload,
        username: form.value.username,
        password: form.value.password,
      })
      ElMessage.success('用户已创建')
    }
    dialogVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  }
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>用户管理</h1>
        <p>管理系统登录账号、角色分配与启用状态</p>
      </div>
      <div class="page-actions">
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button v-if="canManage" type="primary" :icon="Plus" @click="openDialog()">新建用户</el-button>
      </div>
    </div>

    <el-row :gutter="16" class="stat-row">
      <el-col :span="8">
        <div class="op-stat-card stat-card-plain">
          <div class="stat-title">用户总数</div>
          <div class="stat-value">{{ stats.total }}</div>
        </div>
      </el-col>
      <el-col :span="8">
        <div class="op-stat-card stat-card-plain">
          <div class="stat-title">启用中</div>
          <div class="stat-value success">{{ stats.active }}</div>
        </div>
      </el-col>
      <el-col :span="8">
        <div class="op-stat-card stat-card-plain">
          <div class="stat-title">已禁用</div>
          <div class="stat-value muted">{{ stats.inactive }}</div>
        </div>
      </el-col>
    </el-row>

    <el-card shadow="never">
      <el-form :inline="true" class="filters" @submit.prevent>
        <el-form-item label="搜索">
          <el-input
            v-model="filters.keyword"
            :prefix-icon="Search"
            clearable
            placeholder="用户名 / 显示名 / 邮箱"
            style="width: 220px"
          />
        </el-form-item>
        <el-form-item label="角色">
          <el-select v-model="filters.roleId" clearable placeholder="全部" style="width: 140px">
            <el-option v-for="r in roles" :key="r.id" :label="r.name" :value="r.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="filters.status" clearable placeholder="全部" style="width: 110px">
            <el-option label="启用" value="active" />
            <el-option label="禁用" value="inactive" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button @click="resetFilters">重置</el-button>
        </el-form-item>
      </el-form>

      <el-table v-loading="loading" :data="filteredUsers" stripe empty-text="暂无用户">
        <el-table-column prop="username" label="用户名" width="130" />
        <el-table-column label="显示名" width="130">
          <template #default="{ row }">{{ row.display_name || '-' }}</template>
        </el-table-column>
        <el-table-column label="邮箱" min-width="180">
          <template #default="{ row }">{{ row.email || '-' }}</template>
        </el-table-column>
        <el-table-column label="认证" width="80">
          <template #default="{ row }">
            <el-tag size="small" :type="row.auth_source === 'ldap' ? 'warning' : 'info'">
              {{ authSourceLabel(row.auth_source) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="角色" min-width="160">
          <template #default="{ row }">
            <el-tag v-for="r in row.roles" :key="r.id" size="small" class="tag-gap">{{ r.name }}</el-tag>
            <span v-if="!row.roles.length" class="text-muted">未分配</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="88">
          <template #default="{ row }">
            <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
              {{ row.is_active ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="超管" width="72">
          <template #default="{ row }">
            <el-tag v-if="row.is_superuser" type="danger" size="small">是</el-tag>
            <span v-else class="text-muted">否</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" width="170">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column v-if="canManage" label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDialog(row)">编辑</el-button>
            <el-button
              link
              type="danger"
              :disabled="!canDeleteUser(row)"
              @click="removeUser(row)"
            >
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>

  <el-dialog v-model="dialogVisible" :title="editingUser ? '编辑用户' : '新建用户'" width="520px" destroy-on-close>
    <el-form label-width="88px">
      <el-form-item label="用户名" required>
        <el-input v-model="form.username" :disabled="!!editingUser" placeholder="登录账号" />
      </el-form-item>
      <el-form-item v-if="!editingUser || isLocalUser" :label="editingUser ? '重置密码' : '密码'" :required="!editingUser">
        <el-input
          v-model="form.password"
          type="password"
          show-password
          autocomplete="new-password"
          :placeholder="editingUser ? '填写新密码并保存即可重置（留空不修改）' : '至少 8 位，须含字母和数字'"
        />
        <p v-if="editingUser" class="field-hint">管理员可为本地用户重置登录密码。</p>
      </el-form-item>
      <el-form-item v-else-if="editingUser" label="密码">
        <span class="text-muted">LDAP 用户请在目录服务中修改密码，本系统不支持重置</span>
      </el-form-item>
      <el-form-item label="显示名">
        <el-input v-model="form.display_name" placeholder="可选" />
      </el-form-item>
      <el-form-item label="邮箱">
        <el-input v-model="form.email" placeholder="可选" />
      </el-form-item>
      <el-form-item v-if="!editingIsSuperuser" label="角色">
        <el-select v-model="form.role_ids" multiple placeholder="选择角色" style="width: 100%">
          <el-option v-for="r in roles" :key="r.id" :label="r.name" :value="r.id" />
        </el-select>
      </el-form-item>
      <el-form-item v-else label="角色">
        <span class="text-muted">超级管理员拥有全部权限，无需分配角色</span>
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="form.is_active" :disabled="editingIsSuperuser" />
        <span v-if="editingIsSuperuser" class="text-muted field-inline-hint">超级管理员不可禁用</span>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.stat-row {
  margin-bottom: 16px;
}

.stat-card-plain {
  cursor: default;
}

.stat-card-plain:hover {
  transform: none;
}

.stat-value.success {
  color: var(--el-color-success);
}

.stat-value.muted {
  color: var(--op-text-muted);
}

.filters {
  margin-bottom: 4px;
}

.tag-gap {
  margin: 2px 4px 2px 0;
}

.text-muted {
  color: var(--op-text-muted);
  font-size: 13px;
}

.field-hint {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.field-inline-hint {
  margin-left: 10px;
  font-size: 12px;
}
</style>
