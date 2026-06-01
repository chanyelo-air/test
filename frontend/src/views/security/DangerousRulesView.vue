<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { securityApi, type DangerousRule } from '@/api'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const canManage = computed(() => auth.hasPermission('security:manage'))

const rules = ref<DangerousRule[]>([])
const loading = ref(false)
const dialogVisible = ref(false)
const editing = ref<DangerousRule | null>(null)
const form = ref({
  name: '',
  pattern: '',
  description: '',
  enabled: true,
  apply_webssh: true,
  apply_job: true,
})

function resetForm() {
  form.value = {
    name: '',
    pattern: '',
    description: '',
    enabled: true,
    apply_webssh: true,
    apply_job: true,
  }
}

async function load() {
  loading.value = true
  try {
    const { data } = await securityApi.dangerousRules()
    rules.value = data
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editing.value = null
  resetForm()
  dialogVisible.value = true
}

function openEdit(row: DangerousRule) {
  editing.value = row
  form.value = {
    name: row.name,
    pattern: row.pattern,
    description: row.description || '',
    enabled: row.enabled,
    apply_webssh: row.apply_webssh,
    apply_job: row.apply_job,
  }
  dialogVisible.value = true
}

async function save() {
  if (!form.value.name.trim() || !form.value.pattern.trim()) {
    ElMessage.warning('请填写规则名称和正则表达式')
    return
  }
  const payload = { ...form.value }
  if (editing.value) {
    await securityApi.updateRule(editing.value.id, payload)
    ElMessage.success('规则已更新')
  } else {
    await securityApi.createRule(payload)
    ElMessage.success('规则已创建')
  }
  dialogVisible.value = false
  await load()
}

async function remove(row: DangerousRule) {
  if (row.is_builtin) {
    ElMessage.warning('内置规则不可删除，可禁用')
    return
  }
  await ElMessageBox.confirm(`确定删除规则「${row.name}」？`, '确认', { type: 'warning' })
  await securityApi.deleteRule(row.id)
  ElMessage.success('已删除')
  await load()
}

async function toggleEnabled(row: DangerousRule, val: string | number | boolean) {
  if (!canManage.value) return
  await securityApi.updateRule(row.id, { enabled: Boolean(val) })
  await load()
}

onMounted(load)
</script>

<template>
  <el-card>
    <div class="toolbar">
      <p class="page-toolbar-hint" style="margin: 0">
        危险命令禁止规则，同时应用于 WebSSH 交互命令与批量作业脚本（按行匹配正则）。
      </p>
      <el-button v-if="canManage" type="primary" @click="openCreate">新增规则</el-button>
    </div>

    <el-table v-loading="loading" :data="rules" stripe style="margin-top: 16px">
      <el-table-column prop="name" label="规则名" width="140" />
      <el-table-column prop="description" label="说明" min-width="160" />
      <el-table-column prop="pattern" label="正则表达式" min-width="220">
        <template #default="{ row }">
          <code class="pattern">{{ row.pattern }}</code>
        </template>
      </el-table-column>
      <el-table-column label="WebSSH" width="90" align="center">
        <template #default="{ row }">
          <el-tag :type="row.apply_webssh ? 'success' : 'info'" size="small">
            {{ row.apply_webssh ? '是' : '否' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="批量作业" width="90" align="center">
        <template #default="{ row }">
          <el-tag :type="row.apply_job ? 'success' : 'info'" size="small">
            {{ row.apply_job ? '是' : '否' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="90" align="center">
        <template #default="{ row }">
          <el-switch
            v-if="canManage"
            :model-value="row.enabled"
            @change="(val) => toggleEnabled(row, val)"
          />
          <el-tag v-else :type="row.enabled ? 'success' : 'info'" size="small">
            {{ row.enabled ? '启用' : '禁用' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="类型" width="80">
        <template #default="{ row }">
          <el-tag v-if="row.is_builtin" size="small">内置</el-tag>
          <span v-else>自定义</span>
        </template>
      </el-table-column>
      <el-table-column v-if="canManage" label="操作" width="140" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openEdit(row)">编辑</el-button>
          <el-button v-if="!row.is_builtin" link type="danger" @click="remove(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-card>

  <el-dialog v-model="dialogVisible" :title="editing ? '编辑规则' : '新增规则'" width="560px">
    <el-form label-width="100px">
      <el-form-item label="规则名" required>
        <el-input v-model="form.name" :disabled="!!editing?.is_builtin" placeholder="如 custom_rm" />
      </el-form-item>
      <el-form-item label="正则" required>
        <el-input v-model="form.pattern" type="textarea" :rows="2" placeholder="Python 正则，忽略大小写" />
      </el-form-item>
      <el-form-item label="说明">
        <el-input v-model="form.description" placeholder="规则说明" />
      </el-form-item>
      <el-form-item label="应用于">
        <el-checkbox v-model="form.apply_webssh">WebSSH</el-checkbox>
        <el-checkbox v-model="form.apply_job">批量作业</el-checkbox>
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="form.enabled" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">取消</el-button>
      <el-button type="primary" @click="save">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 16px;
}
.pattern {
  font-size: 12px;
  word-break: break-all;
}
</style>
