<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  jobsApi,
  type JobMarketplaceCategoryAdmin,
  type JobMarketplaceTemplateAdmin,
} from '@/api'

const adminCategories = ref<JobMarketplaceCategoryAdmin[]>([])
const adminTemplates = ref<JobMarketplaceTemplateAdmin[]>([])
const loading = ref(false)
const categoryDialogVisible = ref(false)
const templateDialogVisible = ref(false)
const editingCategory = ref<JobMarketplaceCategoryAdmin | null>(null)
const editingTemplate = ref<JobMarketplaceTemplateAdmin | null>(null)

const categoryForm = ref({
  key: '',
  label: '',
  sort_order: 0,
  is_active: true,
})

const templateForm = ref({
  key: '',
  name: '',
  category_key: '',
  description: '',
  script: '',
  timeout_seconds: 120,
  tagsText: '',
  sort_order: 0,
  is_active: true,
})

async function loadAll() {
  loading.value = true
  try {
    const [cats, tpls] = await Promise.all([
      jobsApi.adminMarketplaceCategories(),
      jobsApi.adminMarketplaceTemplates(),
    ])
    adminCategories.value = cats.data
    adminTemplates.value = tpls.data
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载市场配置失败')
  } finally {
    loading.value = false
  }
}

function openCategoryDialog(row?: JobMarketplaceCategoryAdmin) {
  editingCategory.value = row || null
  categoryForm.value = row
    ? {
        key: row.key,
        label: row.label,
        sort_order: row.sort_order,
        is_active: row.is_active,
      }
    : { key: '', label: '', sort_order: 0, is_active: true }
  categoryDialogVisible.value = true
}

async function saveCategory() {
  if (!categoryForm.value.label.trim()) {
    ElMessage.warning('请填写分类名称')
    return
  }
  try {
    if (editingCategory.value) {
      await jobsApi.updateMarketplaceCategory(editingCategory.value.id, {
        label: categoryForm.value.label.trim(),
        sort_order: categoryForm.value.sort_order,
        is_active: categoryForm.value.is_active,
      })
      ElMessage.success('分类已更新')
    } else {
      if (!categoryForm.value.key.trim()) {
        ElMessage.warning('请填写分类标识')
        return
      }
      await jobsApi.createMarketplaceCategory({
        key: categoryForm.value.key.trim(),
        label: categoryForm.value.label.trim(),
        sort_order: categoryForm.value.sort_order,
        is_active: categoryForm.value.is_active,
      })
      ElMessage.success('分类已创建')
    }
    categoryDialogVisible.value = false
    await loadAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  }
}

async function deleteCategory(row: JobMarketplaceCategoryAdmin) {
  await ElMessageBox.confirm(`确定删除分类「${row.label}」？需先清空该分类下模板。`, '确认')
  try {
    await jobsApi.deleteMarketplaceCategory(row.id)
    ElMessage.success('分类已删除')
    await loadAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

function openTemplateDialog(row?: JobMarketplaceTemplateAdmin) {
  editingTemplate.value = row || null
  templateForm.value = row
    ? {
        key: row.key,
        name: row.name,
        category_key: row.category,
        description: row.description,
        script: row.script,
        timeout_seconds: row.timeout_seconds,
        tagsText: row.tags.join(', '),
        sort_order: row.sort_order,
        is_active: row.is_active,
      }
    : {
        key: '',
        name: '',
        category_key: adminCategories.value[0]?.key || '',
        description: '',
        script: '',
        timeout_seconds: 120,
        tagsText: '',
        sort_order: 0,
        is_active: true,
      }
  templateDialogVisible.value = true
}

function parseTags(text: string) {
  return text
    .split(/[,，]/)
    .map((t) => t.trim())
    .filter(Boolean)
}

async function saveTemplate() {
  const form = templateForm.value
  if (!form.name.trim() || !form.script.trim()) {
    ElMessage.warning('请填写模板名称和脚本')
    return
  }
  if (!form.category_key) {
    ElMessage.warning('请选择分类')
    return
  }
  const tags = parseTags(form.tagsText)
  try {
    if (editingTemplate.value) {
      await jobsApi.updateMarketplaceTemplate(editingTemplate.value.id, {
        name: form.name.trim(),
        category_key: form.category_key,
        description: form.description.trim(),
        script: form.script,
        timeout_seconds: form.timeout_seconds,
        tags,
        sort_order: form.sort_order,
        is_active: form.is_active,
      })
      ElMessage.success('市场模板已更新')
    } else {
      if (!form.key.trim()) {
        ElMessage.warning('请填写模板标识')
        return
      }
      await jobsApi.createMarketplaceTemplate({
        key: form.key.trim(),
        name: form.name.trim(),
        category_key: form.category_key,
        description: form.description.trim(),
        script: form.script,
        timeout_seconds: form.timeout_seconds,
        tags,
        sort_order: form.sort_order,
        is_active: form.is_active,
      })
      ElMessage.success('市场模板已创建')
    }
    templateDialogVisible.value = false
    await loadAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  }
}

async function deleteTemplate(row: JobMarketplaceTemplateAdmin) {
  await ElMessageBox.confirm(`确定删除市场模板「${row.name}」？`, '确认')
  try {
    await jobsApi.deleteMarketplaceTemplate(row.id)
    ElMessage.success('模板已删除')
    await loadAll()
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '删除失败')
  }
}

onMounted(loadAll)
</script>

<template>
  <el-card v-loading="loading">
    <p class="page-desc">配置全局作业模板市场，所有项目共用。用户在「批量作业 → 模板市场」中浏览并导入。</p>

    <div class="admin-section">
      <div class="admin-section-head">
        <h4>分类</h4>
        <el-button type="primary" size="small" @click="openCategoryDialog()">新建分类</el-button>
      </div>
      <el-table :data="adminCategories" stripe size="small">
        <el-table-column prop="key" label="标识" width="120" />
        <el-table-column prop="label" label="名称" />
        <el-table-column prop="sort_order" label="排序" width="80" />
        <el-table-column label="启用" width="80">
          <template #default="{ row }">
            <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
              {{ row.is_active ? '是' : '否' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140">
          <template #default="{ row }">
            <el-button link type="primary" @click="openCategoryDialog(row)">编辑</el-button>
            <el-button link type="danger" @click="deleteCategory(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <div class="admin-section">
      <div class="admin-section-head">
        <h4>市场模板</h4>
        <el-button type="primary" size="small" @click="openTemplateDialog()">新建模板</el-button>
      </div>
      <el-table :data="adminTemplates" stripe size="small">
        <el-table-column prop="key" label="标识" width="140" />
        <el-table-column prop="name" label="名称" />
        <el-table-column prop="category_label" label="分类" width="100" />
        <el-table-column prop="timeout_seconds" label="超时" width="80" />
        <el-table-column prop="sort_order" label="排序" width="80" />
        <el-table-column label="启用" width="80">
          <template #default="{ row }">
            <el-tag :type="row.is_active ? 'success' : 'info'" size="small">
              {{ row.is_active ? '是' : '否' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140">
          <template #default="{ row }">
            <el-button link type="primary" @click="openTemplateDialog(row)">编辑</el-button>
            <el-button link type="danger" @click="deleteTemplate(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </el-card>

  <el-dialog
    v-model="categoryDialogVisible"
    :title="editingCategory ? '编辑分类' : '新建分类'"
    width="480px"
  >
    <el-form label-width="90px">
      <el-form-item label="标识" required>
        <el-input v-model="categoryForm.key" :disabled="!!editingCategory" placeholder="如 inspect" />
      </el-form-item>
      <el-form-item label="名称" required>
        <el-input v-model="categoryForm.label" placeholder="如 巡检" />
      </el-form-item>
      <el-form-item label="排序">
        <el-input-number v-model="categoryForm.sort_order" :min="0" :max="9999" />
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="categoryForm.is_active" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="categoryDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveCategory">保存</el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="templateDialogVisible"
    :title="editingTemplate ? '编辑市场模板' : '新建市场模板'"
    width="720px"
  >
    <el-form label-width="90px">
      <el-form-item label="标识" required>
        <el-input v-model="templateForm.key" :disabled="!!editingTemplate" placeholder="如 inspect-resources" />
      </el-form-item>
      <el-form-item label="名称" required>
        <el-input v-model="templateForm.name" />
      </el-form-item>
      <el-form-item label="分类" required>
        <el-select v-model="templateForm.category_key" style="width: 100%">
          <el-option
            v-for="cat in adminCategories"
            :key="cat.key"
            :label="cat.label"
            :value="cat.key"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="说明">
        <el-input v-model="templateForm.description" type="textarea" :rows="2" />
      </el-form-item>
      <el-form-item label="超时(秒)">
        <el-input-number v-model="templateForm.timeout_seconds" :min="10" :max="3600" />
      </el-form-item>
      <el-form-item label="标签">
        <el-input v-model="templateForm.tagsText" placeholder="逗号分隔，如 linux, 巡检" />
      </el-form-item>
      <el-form-item label="排序">
        <el-input-number v-model="templateForm.sort_order" :min="0" :max="9999" />
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="templateForm.is_active" />
      </el-form-item>
      <el-form-item label="脚本" required>
        <el-input v-model="templateForm.script" type="textarea" :rows="10" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="templateDialogVisible = false">取消</el-button>
      <el-button type="primary" @click="saveTemplate">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.page-desc {
  margin: 0 0 20px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}
.admin-section + .admin-section {
  margin-top: 24px;
}
.admin-section-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}
.admin-section-head h4 {
  margin: 0;
  font-size: 15px;
}
</style>
