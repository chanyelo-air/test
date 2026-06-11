<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { projectApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { useProjectStore } from '@/stores/project'
import { formatLocalDateTime } from '@/utils/datetime'

const auth = useAuthStore()
const projectStore = useProjectStore()

const canManageDir = computed(() => auth.hasPermission('settings:manage'))

const directories = ref<any[]>([])
const dirDialogVisible = ref(false)
const editingDir = ref<any>(null)
const dirForm = ref({ name: '', code: '', description: '', is_active: true })

async function loadDirectories() {
  const { data } = await projectApi.list()
  directories.value = data
  await projectStore.fetchProjects()
}

function openDirDialog(dir?: any) {
  editingDir.value = dir || null
  dirForm.value = dir
    ? { name: dir.name, code: dir.code, description: dir.description || '', is_active: dir.is_active }
    : { name: '', code: '', description: '', is_active: true }
  dirDialogVisible.value = true
}

async function saveDir() {
  if (!dirForm.value.name.trim()) {
    ElMessage.warning('请填写项目名称')
    return
  }
  if (editingDir.value) {
    await projectApi.update(editingDir.value.id, {
      name: dirForm.value.name,
      description: dirForm.value.description,
      is_active: dirForm.value.is_active,
    })
    ElMessage.success('项目已更新')
  } else {
    if (!dirForm.value.code.trim()) {
      ElMessage.warning('请填写项目编码')
      return
    }
    await projectApi.create({
      name: dirForm.value.name,
      code: dirForm.value.code,
      description: dirForm.value.description,
    })
    ElMessage.success('项目已创建')
  }
  dirDialogVisible.value = false
  await loadDirectories()
}

async function deleteDir(dir: any) {
  if (dir.code === 'default') {
    ElMessage.warning('默认项目不可删除')
    return
  }
  await ElMessageBox.confirm(`确定删除项目「${dir.name}」及其下所有应用？`, '确认', { type: 'warning' })
  await projectApi.delete(dir.id)
  ElMessage.success('项目已删除')
  await loadDirectories()
}

onMounted(loadDirectories)
</script>

<template>
  <div class="project-config-panel">
    <div class="panel-toolbar">
      <el-button v-if="canManageDir" type="primary" @click="openDirDialog()">新建项目</el-button>
    </div>
    <el-table :data="directories" stripe>
      <el-table-column prop="name" label="名称" min-width="120" />
      <el-table-column prop="code" label="编码" width="100" />
      <el-table-column prop="description" label="描述" min-width="160" show-overflow-tooltip />
      <el-table-column label="状态" width="80">
        <template #default="{ row }">
          <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
            {{ row.is_active ? '启用' : '停用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="180">
        <template #default="{ row }">{{ formatLocalDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column v-if="canManageDir" label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDirDialog(row)">编辑</el-button>
          <el-button
            link
            type="danger"
            size="small"
            :disabled="row.code === 'default'"
            @click="deleteDir(row)"
          >
            删除
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>

  <el-dialog v-model="dirDialogVisible" :title="editingDir ? '编辑项目' : '新建项目'" width="460px">
    <el-form label-width="80px">
      <el-form-item label="名称" required>
        <el-input v-model="dirForm.name" placeholder="如：生产环境" />
      </el-form-item>
      <el-form-item v-if="!editingDir" label="编码" required>
        <el-input v-model="dirForm.code" placeholder="如：prod" />
      </el-form-item>
      <el-form-item v-else label="编码">
        <el-input :model-value="editingDir.code" disabled />
      </el-form-item>
      <el-form-item label="描述">
        <el-input v-model="dirForm.description" />
      </el-form-item>
      <el-form-item v-if="editingDir" label="状态">
        <el-switch v-model="dirForm.is_active" active-text="启用" inactive-text="停用" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dirDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveDir">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.panel-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 16px;
}
</style>
