<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh, Search } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { rbacApi, type RbacPermission, type RbacRole } from '@/api'
import {
  collectChildCodes,
  collectGroupCodes,
  type PermissionNavChild,
  type PermissionNavGroup,
} from '@/config/permissionNavGroups'

const auth = useAuthStore()
const roles = ref<RbacRole[]>([])
const permissions = ref<RbacPermission[]>([])
const permissionNavGroups = ref<PermissionNavGroup[]>([])
const loading = ref(false)
const dialogVisible = ref(false)
const editingRole = ref<RbacRole | null>(null)
const keyword = ref('')

const form = ref({
  name: '',
  description: '',
  permission_ids: [] as number[],
})

const canManage = computed(() => auth.hasPermission('role:manage'))

const BUILTIN_ROLES = new Set(['admin', 'viewer'])

function canDeleteRole(role: RbacRole) {
  return !BUILTIN_ROLES.has(role.name)
}

const permByCode = computed(() => new Map(permissions.value.map((p) => [p.code, p])))

function resolvePerms(codes: string[]): RbacPermission[] {
  return codes.map((code) => permByCode.value.get(code)).filter(Boolean) as RbacPermission[]
}

function permDisplayName(p: RbacPermission, child?: PermissionNavChild) {
  return child?.labels?.[p.code]?.name ?? p.name
}

function permDisplayDesc(p: RbacPermission, child?: PermissionNavChild) {
  return child?.labels?.[p.code]?.description ?? p.description
}

function permIdsFromCodes(codes: string[]): number[] {
  return resolvePerms(codes).map((p) => p.id)
}

function isCodesAllSelected(codes: string[]) {
  const ids = permIdsFromCodes(codes)
  return ids.length > 0 && ids.every((id) => form.value.permission_ids.includes(id))
}

function isCodesIndeterminate(codes: string[]) {
  const ids = permIdsFromCodes(codes)
  const selected = ids.filter((id) => form.value.permission_ids.includes(id)).length
  return selected > 0 && selected < ids.length
}

function toggleCodes(codes: string[], checked: boolean) {
  const ids = permIdsFromCodes(codes)
  if (checked) {
    form.value.permission_ids = [...new Set([...form.value.permission_ids, ...ids])]
  } else {
    form.value.permission_ids = form.value.permission_ids.filter((id) => !ids.includes(id))
  }
}

function isGroupAllSelected(group: PermissionNavGroup) {
  return isCodesAllSelected(collectGroupCodes(group))
}

function isGroupIndeterminate(group: PermissionNavGroup) {
  return isCodesIndeterminate(collectGroupCodes(group))
}

function toggleGroup(group: PermissionNavGroup, checked: boolean) {
  toggleCodes(collectGroupCodes(group), checked)
}

function isChildAllSelected(child: PermissionNavChild) {
  return isCodesAllSelected(collectChildCodes(child))
}

function isChildIndeterminate(child: PermissionNavChild) {
  return isCodesIndeterminate(collectChildCodes(child))
}

function toggleChild(child: PermissionNavChild, checked: boolean) {
  toggleCodes(collectChildCodes(child), checked)
}

function groupPermCount(group: PermissionNavGroup) {
  return resolvePerms(collectGroupCodes(group)).length
}

function childPermCount(child: PermissionNavChild) {
  return resolvePerms(collectChildCodes(child)).length
}

const filteredRoles = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return roles.value
  return roles.value.filter((r) => {
    const permText = r.permissions.map((p) => `${p.code} ${p.name}`).join(' ')
    return `${r.name} ${r.description || ''} ${permText}`.toLowerCase().includes(kw)
  })
})

async function load() {
  loading.value = true
  try {
    const [r, p, g] = await Promise.all([
      rbacApi.roles(),
      rbacApi.permissions(),
      rbacApi.permissionNavGroups(),
    ])
    roles.value = r.data
    permissions.value = p.data
    permissionNavGroups.value = g.data
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载角色失败')
  } finally {
    loading.value = false
  }
}

function openDialog(role?: RbacRole) {
  editingRole.value = role || null
  form.value = role
    ? {
        name: role.name,
        description: role.description || '',
        permission_ids: role.permissions.map((p) => p.id),
      }
    : { name: '', description: '', permission_ids: [] }
  dialogVisible.value = true
}

async function save() {
  if (!form.value.name.trim()) {
    ElMessage.warning('请填写角色名称')
    return
  }
  try {
    if (editingRole.value) {
      await rbacApi.updateRole(editingRole.value.id, form.value)
      ElMessage.success('角色已更新')
    } else {
      await rbacApi.createRole(form.value)
      ElMessage.success('角色已创建')
    }
    dialogVisible.value = false
    await load()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  }
}

async function removeRole(role: RbacRole) {
  try {
    await ElMessageBox.confirm(
      `确定删除角色「${role.name}」？删除后不可恢复，关联的资产授权也会被移除。`,
      '删除角色',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
    await rbacApi.deleteRole(role.id)
    ElMessage.success('角色已删除')
    await load()
  } catch (e: any) {
    if (e === 'cancel' || e === 'close') return
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

onMounted(load)
</script>

<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>角色权限</h1>
        <p>按角色聚合功能权限，控制菜单与操作可见范围</p>
      </div>
      <div class="page-actions">
        <el-button :icon="Refresh" @click="load">刷新</el-button>
        <el-button v-if="canManage" type="primary" :icon="Plus" @click="openDialog()">新建角色</el-button>
      </div>
    </div>

    <el-card shadow="never">
      <div class="table-toolbar">
        <el-input
          v-model="keyword"
          :prefix-icon="Search"
          clearable
          placeholder="搜索角色名 / 描述 / 权限"
          style="width: 280px"
        />
      </div>

      <el-table v-loading="loading" :data="filteredRoles" stripe empty-text="暂无角色">
        <el-table-column prop="name" label="角色" width="140">
          <template #default="{ row }">
            <span class="role-name">{{ row.name }}</span>
            <el-tag v-if="row.name === 'admin'" size="small" type="danger" class="tag-gap">内置</el-tag>
            <el-tag v-else-if="row.name === 'viewer'" size="small" type="info" class="tag-gap">内置</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="描述" min-width="180">
          <template #default="{ row }">{{ row.description || '-' }}</template>
        </el-table-column>
        <el-table-column label="权限数" width="90" align="center">
          <template #default="{ row }">
            <el-tag type="info" size="small">{{ row.permissions.length }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="权限预览" min-width="320">
          <template #default="{ row }">
            <template v-if="row.permissions.length">
              <el-tag v-for="p in row.permissions.slice(0, 4)" :key="p.id" size="small" class="tag-gap">
                {{ p.name }}
              </el-tag>
              <el-tag v-if="row.permissions.length > 4" size="small" type="info" class="tag-gap">
                +{{ row.permissions.length - 4 }}
              </el-tag>
            </template>
            <span v-else class="text-muted">未配置权限</span>
          </template>
        </el-table-column>
        <el-table-column v-if="canManage" label="操作" width="120" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openDialog(row)">编辑</el-button>
            <el-button v-if="canDeleteRole(row)" link type="danger" @click="removeRole(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
  </div>

  <el-dialog
    v-model="dialogVisible"
    :title="editingRole ? `编辑角色 · ${editingRole.name}` : '新建角色'"
    width="720px"
    top="6vh"
    destroy-on-close
  >
    <el-form label-width="72px">
      <el-form-item label="名称" required>
        <el-input v-model="form.name" :disabled="editingRole?.name === 'admin'" placeholder="如 operator" />
      </el-form-item>
      <el-form-item label="描述">
        <el-input v-model="form.description" placeholder="角色用途说明" />
      </el-form-item>
      <el-form-item label="权限">
        <div class="perm-panel">
          <div v-for="group in permissionNavGroups" :key="group.key" class="nav-group">
            <div class="nav-group-head">
              <el-checkbox
                :model-value="isGroupAllSelected(group)"
                :indeterminate="isGroupIndeterminate(group)"
                @change="(v: boolean) => toggleGroup(group, v)"
              >
                {{ group.title }}
              </el-checkbox>
              <span class="perm-count">{{ groupPermCount(group) }} 项</span>
            </div>

            <template v-if="group.children?.length">
              <div v-for="child in group.children" :key="child.title" class="nav-child">
                <div class="nav-child-head">
                  <el-checkbox
                    :model-value="isChildAllSelected(child)"
                    :indeterminate="isChildIndeterminate(child)"
                    @change="(v: boolean) => toggleChild(child, v)"
                  >
                    {{ child.title }}
                  </el-checkbox>
                  <span class="perm-count">{{ childPermCount(child) }} 项</span>
                </div>
                <el-checkbox-group v-model="form.permission_ids" class="perm-list">
                  <el-checkbox
                    v-for="p in resolvePerms(child.codes)"
                    :key="`${child.title}-${p.id}`"
                    :label="p.id"
                    class="perm-item"
                  >
                    <span class="perm-name">{{ permDisplayName(p, child) }}</span>
                    <span v-if="permDisplayDesc(p, child)" class="perm-desc">{{ permDisplayDesc(p, child) }}</span>
                    <span class="perm-code">{{ p.code }}</span>
                  </el-checkbox>
                </el-checkbox-group>
              </div>
            </template>

            <el-checkbox-group v-else-if="group.codes?.length" v-model="form.permission_ids" class="perm-list">
              <el-checkbox
                v-for="p in resolvePerms(group.codes)"
                :key="p.id"
                :label="p.id"
                class="perm-item"
              >
                <span class="perm-name">{{ p.name }}</span>
                <span v-if="p.description" class="perm-desc">{{ p.description }}</span>
                <span class="perm-code">{{ p.code }}</span>
              </el-checkbox>
            </el-checkbox-group>
          </div>
        </div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.table-toolbar {
  margin-bottom: 16px;
}

.role-name {
  font-weight: 600;
}

.tag-gap {
  margin-left: 6px;
}

.text-muted {
  color: var(--op-text-muted);
  font-size: 13px;
}

.perm-panel {
  width: 100%;
  max-height: 460px;
  overflow-y: auto;
  border: 1px solid var(--op-border);
  border-radius: var(--op-radius-sm);
  padding: 12px 16px;
  background: var(--el-fill-color-light);
}

.nav-group + .nav-group {
  margin-top: 16px;
  padding-top: 16px;
  border-top: 1px dashed var(--op-border);
}

.nav-group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
}

.nav-group-head :deep(.el-checkbox__label) {
  font-size: 15px;
  font-weight: 700;
  color: var(--op-text);
}

.nav-child {
  margin-left: 12px;
  margin-bottom: 12px;
  padding-left: 12px;
  border-left: 2px solid #dbeafe;
}

.nav-child-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}

.nav-child-head :deep(.el-checkbox__label) {
  font-size: 13px;
  font-weight: 600;
  color: var(--op-text-secondary);
}

.perm-count {
  font-size: 12px;
  color: var(--op-text-muted);
}

.perm-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px 12px;
}

.perm-item {
  margin: 0 !important;
  height: auto;
  align-items: flex-start;
}

.perm-item :deep(.el-checkbox__label) {
  display: flex;
  flex-direction: column;
  line-height: 1.35;
  white-space: normal;
}

.perm-name {
  font-size: 13px;
  color: var(--op-text);
}

.perm-desc {
  font-size: 11px;
  color: var(--op-text-muted);
}

.perm-code {
  font-size: 11px;
  color: var(--op-text-muted);
  font-family: Consolas, monospace;
}
</style>
