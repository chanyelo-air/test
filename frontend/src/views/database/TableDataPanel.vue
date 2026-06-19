<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, Delete, Plus, SortUp, SortDown, Filter, Close, Edit, Key } from '@element-plus/icons-vue'
import { databaseApi, type ColumnFilterSpec, type TableColumnSpec, type TableDataResult, type TableIndexSpec } from '@/api'

const props = defineProps<{
  visible: boolean
  instanceId: number
  tableName: string
  canEdit: boolean
  initialTab?: 'data' | 'structure' | 'indexes'
  txActive?: boolean
  dataRefreshKey?: number
}>()

const emit = defineEmits<{
  'update:visible': [value: boolean]
  'tx-changed': []
}>()

const activeTab = ref<'data' | 'structure' | 'indexes'>('data')
const structColumns = ref<TableColumnSpec[]>([])
const structLoading = ref(false)
const indexes = ref<TableIndexSpec[]>([])
const indexLoading = ref(false)

const columnDialogVisible = ref(false)
const columnDialogMode = ref<'add' | 'edit'>('add')
const columnSaving = ref(false)
const editingColumnName = ref('')
const columnForm = ref({ name: '', type: 'VARCHAR(255)', nullable: true, default: '', after: '' })

const indexDialogVisible = ref(false)
const indexSaving = ref(false)
const indexForm = ref({ name: '', columns: [] as string[], unique: false })

const FILTER_OPS = [
  { value: 'eq', label: '等于' },
  { value: 'ne', label: '不等于' },
  { value: 'like', label: '包含' },
  { value: 'starts', label: '开头是' },
  { value: 'ends', label: '结尾是' },
  { value: 'gt', label: '大于' },
  { value: 'lt', label: '小于' },
  { value: 'gte', label: '大于等于' },
  { value: 'lte', label: '小于等于' },
  { value: 'null', label: '为空' },
  { value: 'notnull', label: '不为空' },
] as const

const loading = ref(false)
const saving = ref(false)
const data = ref<TableDataResult | null>(null)
const page = ref(1)
const pageSize = ref(10)
const sortBy = ref<string | null>(null)
const sortDir = ref<'asc' | 'desc'>('asc')
const filterRules = ref<ColumnFilterSpec[]>([])
const showFilterBar = ref(false)

const editingRow = ref<number | null>(null)
const editingCol = ref<string | null>(null)
const editDraft = ref('')

const insertVisible = ref(false)
const insertLoading = ref(false)
const insertColumns = ref<TableColumnSpec[]>([])
const insertForm = ref<Record<string, string>>({})

const drawerVisible = computed({
  get: () => props.visible,
  set: (v: boolean) => emit('update:visible', v),
})

const pkSet = computed(() => new Set(data.value?.primary_keys ?? []))
const editable = computed(() => props.canEdit && (data.value?.editable ?? false))
const insertable = computed(() => props.canEdit && (data.value?.insertable ?? false))
const activeFilterCount = computed(() => filterRules.value.filter(f => f.column).length)

function displayValue(val: unknown): string {
  if (val === null || val === undefined) return ''
  if (typeof val === 'object') return JSON.stringify(val)
  return String(val)
}

function extractPrimaryKey(row: Record<string, unknown>): Record<string, unknown> {
  const pk: Record<string, unknown> = {}
  for (const k of data.value?.primary_keys ?? []) pk[k] = row[k]
  return pk
}

function buildFilterPayload(): ColumnFilterSpec[] {
  return filterRules.value
    .filter(f => f.column && (f.op === 'null' || f.op === 'notnull' || (f.value ?? '').trim() !== ''))
    .map(f => ({
      column: f.column,
      op: f.op,
      value: f.op === 'null' || f.op === 'notnull' ? undefined : f.value,
    }))
}

watch(() => props.dataRefreshKey, () => {
  if (props.visible && activeTab.value === 'data') loadData()
})

async function loadData() {
  if (!props.tableName) return
  loading.value = true
  cancelEdit()
  try {
    const filters = buildFilterPayload()
    const { data: res } = await databaseApi.tableData(props.instanceId, props.tableName, {
      page: page.value,
      page_size: pageSize.value,
      sort_by: sortBy.value || undefined,
      sort_dir: sortDir.value,
      filters: filters.length ? JSON.stringify(filters) : undefined,
    })
    data.value = res
  } catch (e: unknown) {
    data.value = null
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '加载失败')
  } finally {
    loading.value = false
  }
}

function pageForOffset(offset: number, pageSize: number, total: number): number {
  const page = Math.floor(offset / pageSize) + 1
  if (total > 0) {
    return Math.min(Math.max(1, page), Math.max(1, Math.ceil(total / pageSize)))
  }
  return Math.max(1, page)
}

function onPageChange(p: number) {
  page.value = p
  loadData()
}

function onSizeChange(s: number) {
  const offset = (page.value - 1) * pageSize.value
  const total = data.value?.total ?? 0
  pageSize.value = s
  page.value = pageForOffset(offset, s, total)
  loadData()
}

function toggleSort(col: string) {
  if (sortBy.value === col) {
    sortDir.value = sortDir.value === 'asc' ? 'desc' : 'asc'
  } else {
    sortBy.value = col
    sortDir.value = 'asc'
  }
  page.value = 1
  loadData()
}

function toggleFilterBar() {
  showFilterBar.value = !showFilterBar.value
  if (showFilterBar.value && !filterRules.value.length) addFilterRule()
}

function addFilterRule() {
  const col = data.value?.columns[0] ?? ''
  filterRules.value.push({ column: col, op: 'like', value: '' })
  showFilterBar.value = true
}

function removeFilterRule(idx: number) {
  filterRules.value.splice(idx, 1)
}

function applyFilters() {
  page.value = 1
  loadData()
}

function clearFilters() {
  filterRules.value = []
  page.value = 1
  loadData()
}

function opNeedsValue(op: string) {
  return op !== 'null' && op !== 'notnull'
}

function startCellEdit(rowIndex: number, col: string, row: Record<string, unknown>) {
  if (!editable.value || pkSet.value.has(col)) return
  editingRow.value = rowIndex
  editingCol.value = col
  editDraft.value = displayValue(row[col])
}

function cancelEdit() {
  editingRow.value = null
  editingCol.value = null
  editDraft.value = ''
}

async function saveCellEdit(row: Record<string, unknown>) {
  if (editingCol.value === null) return
  const col = editingCol.value
  const newVal = editDraft.value
  if (displayValue(row[col]) === newVal) {
    cancelEdit()
    return
  }
  saving.value = true
  try {
    const { data: res } = await databaseApi.updateRow(props.instanceId, props.tableName, {
      primary_key: extractPrimaryKey(row),
      changes: { [col]: newVal === '' ? null : newVal },
    })
    ElMessage.success(res.message)
    cancelEdit()
    await loadData()
    if (res.in_transaction) emit('tx-changed')
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function onCellKeydown(e: KeyboardEvent, row: Record<string, unknown>) {
  if (e.key === 'Enter') { e.preventDefault(); saveCellEdit(row) }
  else if (e.key === 'Escape') cancelEdit()
}

async function deleteRow(row: Record<string, unknown>) {
  try {
    await ElMessageBox.confirm(
      '确定删除此行？删除尚未提交，点「回滚」可恢复数据。',
      '确认删除',
      { type: 'warning' },
    )
    saving.value = true
    const { data: res } = await databaseApi.deleteRow(props.instanceId, props.tableName, { primary_key: extractPrimaryKey(row) })
    ElMessage.success(res.message)
    await loadData()
    if (res.in_transaction) emit('tx-changed')
  } catch (e: unknown) {
    if (e === 'cancel' || (e as { message?: string })?.message === 'cancel') return
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '删除失败')
  } finally {
    saving.value = false
  }
}

function isAutoIncrement(col: TableColumnSpec): boolean {
  return (col.extra || '').toLowerCase().includes('auto_increment')
}

async function openInsertDialog() {
  insertVisible.value = true
  insertLoading.value = true
  insertForm.value = {}
  try {
    const { data: res } = await databaseApi.structure(props.instanceId, props.tableName)
    insertColumns.value = res.columns.filter(c => !isAutoIncrement(c))
    for (const c of insertColumns.value) insertForm.value[c.name] = ''
  } catch (e: unknown) {
    insertColumns.value = []
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '加载表结构失败')
  } finally {
    insertLoading.value = false
  }
}

async function submitInsert() {
  const values: Record<string, unknown> = {}
  for (const col of insertColumns.value) {
    const raw = insertForm.value[col.name]
    if (raw !== undefined && raw !== '') values[col.name] = raw
    else if (col.nullable) values[col.name] = null
  }
  if (!Object.keys(values).length) {
    ElMessage.warning('请至少填写一个字段')
    return
  }
  saving.value = true
  try {
    const { data: res } = await databaseApi.insertRow(props.instanceId, props.tableName, { values })
    ElMessage.success(res.message)
    insertVisible.value = false
    page.value = 1
    await loadData()
    if (res.in_transaction) emit('tx-changed')
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '插入失败')
  } finally {
    saving.value = false
  }
}

watch(
  () => [props.visible, props.tableName, props.instanceId, props.initialTab] as const,
  ([vis, name, , tab]) => {
    if (vis && name) {
      activeTab.value = tab || 'data'
      page.value = 1
      sortBy.value = null
      sortDir.value = 'asc'
      filterRules.value = []
      showFilterBar.value = false
      if (activeTab.value === 'data') loadData()
      else if (activeTab.value === 'structure') loadStructure()
      else loadIndexes()
    } else {
      cancelEdit()
      data.value = null
    }
  },
)

function onTabChange(name: string | number) {
  const tab = String(name) as 'data' | 'structure' | 'indexes'
  if (tab === 'data') loadData()
  else if (tab === 'structure') loadStructure()
  else loadIndexes()
}

async function loadStructure() {
  if (!props.tableName) return
  structLoading.value = true
  try {
    const { data: res } = await databaseApi.structure(props.instanceId, props.tableName)
    structColumns.value = res.columns || []
  } catch (e: unknown) {
    structColumns.value = []
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '加载表结构失败')
  } finally {
    structLoading.value = false
  }
}

async function loadIndexes() {
  if (!props.tableName) return
  indexLoading.value = true
  try {
    const { data: res } = await databaseApi.indexes(props.instanceId, props.tableName)
    indexes.value = res.indexes || []
  } catch (e: unknown) {
    indexes.value = []
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '加载索引失败')
  } finally {
    indexLoading.value = false
  }
}

function openAddColumn() {
  columnDialogMode.value = 'add'
  editingColumnName.value = ''
  columnForm.value = { name: '', type: 'VARCHAR(255)', nullable: true, default: '', after: '' }
  columnDialogVisible.value = true
}

function openEditColumn(col: TableColumnSpec) {
  columnDialogMode.value = 'edit'
  editingColumnName.value = col.name
  columnForm.value = {
    name: col.name,
    type: col.type,
    nullable: col.nullable,
    default: col.default != null ? String(col.default) : '',
    after: '',
  }
  columnDialogVisible.value = true
}

async function submitColumnForm() {
  if (columnDialogMode.value === 'add' && !columnForm.value.name.trim()) {
    ElMessage.warning('请输入列名')
    return
  }
  columnSaving.value = true
  try {
    const body = {
      name: columnForm.value.name.trim(),
      type: columnForm.value.type.trim(),
      nullable: columnForm.value.nullable,
      default: columnForm.value.default.trim() || null,
      after: columnForm.value.after.trim() || null,
    }
    if (columnDialogMode.value === 'add') {
      await databaseApi.addColumn(props.instanceId, props.tableName, body)
      ElMessage.success('列已添加')
    } else {
      await databaseApi.modifyColumn(props.instanceId, props.tableName, editingColumnName.value, body)
      ElMessage.success('列已修改')
    }
    columnDialogVisible.value = false
    await loadStructure()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '操作失败')
  } finally {
    columnSaving.value = false
  }
}

async function removeColumn(col: TableColumnSpec) {
  try {
    await ElMessageBox.confirm(`确定删除列「${col.name}」？此操作不可撤销。`, '删除列', { type: 'warning' })
    await databaseApi.dropColumn(props.instanceId, props.tableName, col.name)
    ElMessage.success('列已删除')
    await loadStructure()
  } catch (e: unknown) {
    if (e === 'cancel' || (e as { message?: string })?.message === 'cancel') return
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '删除失败')
  }
}

function openAddIndex() {
  indexForm.value = {
    name: `idx_${props.tableName}_${Date.now()}`,
    columns: structColumns.value[0] ? [structColumns.value[0].name] : [],
    unique: false,
  }
  if (!structColumns.value.length) {
    loadStructure().then(() => {
      indexForm.value.columns = structColumns.value[0] ? [structColumns.value[0].name] : []
    })
  }
  indexDialogVisible.value = true
}

async function submitIndexForm() {
  if (!indexForm.value.name.trim() || !indexForm.value.columns.length) {
    ElMessage.warning('请填写索引名和列')
    return
  }
  indexSaving.value = true
  try {
    await databaseApi.addIndex(props.instanceId, props.tableName, {
      name: indexForm.value.name.trim(),
      columns: indexForm.value.columns,
      unique: indexForm.value.unique,
    })
    ElMessage.success('索引已创建')
    indexDialogVisible.value = false
    await loadIndexes()
  } catch (e: unknown) {
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '创建失败')
  } finally {
    indexSaving.value = false
  }
}

async function removeIndex(idx: TableIndexSpec) {
  if (idx.name.toUpperCase() === 'PRIMARY') {
    ElMessage.warning('不能删除主键索引')
    return
  }
  try {
    await ElMessageBox.confirm(`确定删除索引「${idx.name}」？`, '删除索引', { type: 'warning' })
    await databaseApi.dropIndex(props.instanceId, props.tableName, idx.name)
    ElMessage.success('索引已删除')
    await loadIndexes()
  } catch (e: unknown) {
    if (e === 'cancel' || (e as { message?: string })?.message === 'cancel') return
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '删除失败')
  }
}
</script>

<template>
  <el-drawer
    v-model="drawerVisible"
    :title="`表设计 · ${tableName}`"
    direction="btt"
    size="78%"
    class="tdp-drawer"
    :close-on-click-modal="false"
  >
    <div class="tdp">
      <el-tabs v-model="activeTab" class="tdp-tabs" @tab-change="onTabChange">
        <el-tab-pane label="数据" name="data" />
        <el-tab-pane label="结构" name="structure" />
        <el-tab-pane label="索引" name="indexes" />
      </el-tabs>

      <template v-if="activeTab === 'data'">
      <el-alert
        v-if="txActive || data?.in_transaction"
        type="warning"
        :closable="false"
        show-icon
        class="tdp-tx-alert"
        title="当前有未提交的增删改"
        description="数据尚未写入数据库。确认无误请点工具栏「提交」，操作失误请点「回滚」恢复。"
      />
      <div class="tdp-toolbar">
        <div class="tdp-info">
          <span v-if="data">共 {{ data.total }} 行</span>
          <el-tag v-if="sortBy" size="small" type="primary">
            排序: {{ sortBy }} {{ sortDir === 'asc' ? '↑' : '↓' }}
          </el-tag>
          <el-tag v-if="activeFilterCount" size="small" type="warning">
            {{ activeFilterCount }} 个筛选
          </el-tag>
          <el-tag v-if="data && !data.editable" size="small" type="warning">无主键，不可改删</el-tag>
          <el-tag v-else-if="!canEdit" size="small" type="info">只读</el-tag>
        </div>
        <div class="tdp-actions">
          <el-button v-if="insertable" size="small" type="primary" :icon="Plus" @click="openInsertDialog">
            新增行
          </el-button>
          <el-button
            size="small"
            :type="showFilterBar ? 'primary' : 'default'"
            :icon="Filter"
            @click="toggleFilterBar"
          >
            筛选
          </el-button>
          <el-button size="small" :icon="Refresh" :loading="loading" @click="loadData">刷新</el-button>
        </div>
      </div>

      <!-- 筛选栏 -->
      <div v-if="showFilterBar" class="tdp-filters">
        <div v-for="(rule, idx) in filterRules" :key="idx" class="tdp-filter-row">
          <el-select v-model="rule.column" size="small" placeholder="列" style="width: 140px">
            <el-option v-for="c in (data?.columns || [])" :key="c" :label="c" :value="c" />
          </el-select>
          <el-select v-model="rule.op" size="small" style="width: 110px">
            <el-option v-for="op in FILTER_OPS" :key="op.value" :label="op.label" :value="op.value" />
          </el-select>
          <el-input
            v-if="opNeedsValue(rule.op)"
            v-model="rule.value"
            size="small"
            placeholder="值"
            style="width: 180px"
            clearable
            @keyup.enter="applyFilters"
          />
          <el-button size="small" text :icon="Close" @click="removeFilterRule(idx)" />
        </div>
        <div class="tdp-filter-actions">
          <el-button size="small" text @click="addFilterRule">+ 添加条件</el-button>
          <el-button size="small" type="primary" @click="applyFilters">应用</el-button>
          <el-button size="small" @click="clearFilters">清除</el-button>
        </div>
      </div>

      <div class="tdp-grid-wrap" v-loading="loading">
        <el-table
          v-if="data?.columns.length"
          :data="data.rows"
          stripe
          border
          size="small"
          height="100%"
          class="tdp-table"
        >
          <el-table-column v-if="editable" label="" width="44" fixed="left">
            <template #default="{ row }">
              <el-button size="small" type="danger" text :icon="Delete" :disabled="saving" @click="deleteRow(row)" />
            </template>
          </el-table-column>

          <el-table-column
            v-for="col in data.columns"
            :key="col"
            :prop="col"
            min-width="120"
            show-overflow-tooltip
          >
            <template #header>
              <span class="tdp-th" :class="{ 'tdp-pk': pkSet.has(col), active: sortBy === col }" @click="toggleSort(col)">
                {{ col }}
                <el-icon v-if="sortBy === col" :size="12">
                  <SortUp v-if="sortDir === 'asc'" /><SortDown v-else />
                </el-icon>
              </span>
            </template>
            <template #default="{ row, $index }">
              <template v-if="editingRow === $index && editingCol === col">
                <el-input
                  v-model="editDraft"
                  size="small"
                  autofocus
                  :disabled="saving"
                  @keydown="onCellKeydown($event, row)"
                  @blur="saveCellEdit(row)"
                />
              </template>
              <span
                v-else
                class="tdp-cell"
                :class="{
                  'tdp-pk-val': pkSet.has(col),
                  'tdp-null': row[col] === null || row[col] === undefined,
                  'tdp-editable': editable && !pkSet.has(col),
                }"
                @dblclick="startCellEdit($index, col, row)"
              >
                {{ row[col] === null ? 'NULL' : row[col] === undefined ? '' : displayValue(row[col]) }}
              </span>
            </template>
          </el-table-column>
        </el-table>
        <div v-else-if="!loading" class="tdp-empty">暂无数据</div>
      </div>

      <div v-if="data" class="tdp-pagination">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="data.total"
          :page-sizes="[10, 30, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          small
          @current-change="onPageChange"
          @size-change="onSizeChange"
        />
      </div>
      </template>

      <template v-else-if="activeTab === 'structure'">
        <div class="tdp-toolbar">
          <span class="tdp-info">共 {{ structColumns.length }} 列</span>
          <div class="tdp-actions">
            <el-button v-if="canEdit" size="small" type="primary" :icon="Plus" @click="openAddColumn">新增列</el-button>
            <el-button size="small" :icon="Refresh" :loading="structLoading" @click="loadStructure">刷新</el-button>
          </div>
        </div>
        <el-table :data="structColumns" v-loading="structLoading" stripe size="small" class="tdp-struct-table">
          <el-table-column prop="name" label="列名" width="160">
            <template #default="{ row }"><code>{{ row.name }}</code></template>
          </el-table-column>
          <el-table-column prop="type" label="类型" width="180" />
          <el-table-column prop="nullable" label="可空" width="80">
            <template #default="{ row }">
              <el-tag :type="row.nullable ? 'warning' : 'success'" size="small">{{ row.nullable ? 'YES' : 'NO' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="default" label="默认值" min-width="120">
            <template #default="{ row }"><code>{{ row.default ?? '—' }}</code></template>
          </el-table-column>
          <el-table-column prop="extra" label="额外" min-width="100" />
          <el-table-column v-if="canEdit" label="操作" width="140" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" size="small" :icon="Edit" @click="openEditColumn(row)">修改</el-button>
              <el-button link type="danger" size="small" :icon="Delete" @click="removeColumn(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </template>

      <template v-else-if="activeTab === 'indexes'">
        <div class="tdp-toolbar">
          <span class="tdp-info">共 {{ indexes.length }} 个索引</span>
          <div class="tdp-actions">
            <el-button v-if="canEdit" size="small" type="primary" :icon="Key" @click="openAddIndex">新建索引</el-button>
            <el-button size="small" :icon="Refresh" :loading="indexLoading" @click="loadIndexes">刷新</el-button>
          </div>
        </div>
        <el-table :data="indexes" v-loading="indexLoading" stripe size="small">
          <el-table-column prop="name" label="索引名" width="200">
            <template #default="{ row }">
              <code>{{ row.name }}</code>
              <el-tag v-if="row.name.toUpperCase() === 'PRIMARY'" size="small" type="danger" style="margin-left:6px">主键</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="columns" label="列" min-width="180">
            <template #default="{ row }">{{ row.columns.join(', ') }}</template>
          </el-table-column>
          <el-table-column prop="unique" label="唯一" width="80">
            <template #default="{ row }">
              <el-tag :type="row.unique ? 'success' : 'info'" size="small">{{ row.unique ? '是' : '否' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="index_type" label="类型" width="100" />
          <el-table-column v-if="canEdit" label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.name.toUpperCase() !== 'PRIMARY'"
                link type="danger" size="small" :icon="Delete"
                @click="removeIndex(row)"
              >删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </div>

    <el-dialog v-model="columnDialogVisible" :title="columnDialogMode === 'add' ? '新增列' : '修改列'" width="520px" append-to-body>
      <el-form label-width="88px" size="small">
        <el-form-item v-if="columnDialogMode === 'add'" label="列名" required>
          <el-input v-model="columnForm.name" placeholder="column_name" />
        </el-form-item>
        <el-form-item label="类型" required>
          <el-input v-model="columnForm.type" placeholder="VARCHAR(255)" />
        </el-form-item>
        <el-form-item label="可空">
          <el-switch v-model="columnForm.nullable" />
        </el-form-item>
        <el-form-item label="默认值">
          <el-input v-model="columnForm.default" placeholder="NULL 或 0 或 'text'" />
        </el-form-item>
        <el-form-item v-if="columnDialogMode === 'add'" label="插入位置">
          <el-select v-model="columnForm.after" clearable placeholder="末尾（默认）" style="width:100%">
            <el-option v-for="c in structColumns" :key="c.name" :label="`在 ${c.name} 之后`" :value="c.name" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="columnDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="columnSaving" @click="submitColumnForm">确定</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="indexDialogVisible" title="新建索引" width="520px" append-to-body>
      <el-form label-width="88px" size="small">
        <el-form-item label="索引名" required>
          <el-input v-model="indexForm.name" />
        </el-form-item>
        <el-form-item label="索引列" required>
          <el-select v-model="indexForm.columns" multiple filterable style="width:100%">
            <el-option v-for="c in structColumns" :key="c.name" :label="c.name" :value="c.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="唯一索引">
          <el-switch v-model="indexForm.unique" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="indexDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="indexSaving" @click="submitIndexForm">创建</el-button>
      </template>
    </el-dialog>

    <!-- 新增行 -->
    <el-dialog v-model="insertVisible" title="新增行" width="560px" append-to-body :close-on-click-modal="false">
      <div v-loading="insertLoading">
        <el-form label-width="120px" size="small">
          <el-form-item
            v-for="col in insertColumns"
            :key="col.name"
            :label="col.name"
          >
            <el-input
              v-model="insertForm[col.name]"
              :placeholder="`${col.type}${col.nullable ? '，可空' : '，必填'}${pkSet.has(col.name) ? '，主键' : ''}`"
            />
          </el-form-item>
        </el-form>
        <div v-if="!insertLoading && !insertColumns.length" class="tdp-empty">无可用字段</div>
      </div>
      <template #footer>
        <el-button @click="insertVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitInsert">插入</el-button>
      </template>
    </el-dialog>
  </el-drawer>
</template>

<style scoped>
.tdp { height: 100%; display: flex; flex-direction: column; gap: 10px; }
.tdp-tabs :deep(.el-tabs__header) { margin-bottom: 8px; }
.tdp-struct-table { flex: 1; }
.tdp-tx-alert { margin: 0 0 8px; flex-shrink: 0; }
.tdp-toolbar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
.tdp-info { display: flex; align-items: center; gap: 8px; font-size: 13px; color: var(--wb-text-secondary); flex-wrap: wrap; }
.tdp-actions { display: flex; gap: 8px; }
.tdp-filters {
  padding: 10px; background: var(--wb-surface-muted); border: 1px solid var(--wb-border-subtle);
  border-radius: var(--op-radius, 2px); display: flex; flex-direction: column; gap: 8px;
}
.tdp-filter-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.tdp-filter-actions { display: flex; gap: 8px; }
.tdp-grid-wrap { flex: 1; min-height: 0; border: 1px solid var(--wb-border-subtle); border-radius: var(--op-radius, 2px); overflow: hidden; }
.tdp-table :deep(.el-table__header th) { background: var(--wb-grid-header); font-size: 12px; }
.tdp-th { cursor: pointer; user-select: none; display: inline-flex; align-items: center; gap: 2px; }
.tdp-th:hover, .tdp-th.active { color: var(--wb-accent); }
.tdp-cell { font-family: Consolas, monospace; font-size: 12px; display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tdp-editable { cursor: pointer; }
.tdp-editable:hover { background: var(--wb-hover); border-radius: 2px; }
.tdp-pk { color: var(--wb-accent); font-weight: 600; }
.tdp-pk-val { color: var(--wb-text-secondary); background: var(--wb-surface-muted); }
.tdp-null { color: var(--wb-text-hint); font-style: italic; }
.tdp-empty { text-align: center; padding: 24px; color: var(--wb-text-hint); }
.tdp-pagination { display: flex; justify-content: flex-end; }
</style>

<style>
.tdp-drawer .el-drawer__header { margin-bottom: 0; padding: 14px 20px; border-bottom: 1px solid var(--wb-border-subtle); }
.tdp-drawer .el-drawer__body { padding: 12px 20px 20px; display: flex; flex-direction: column; }
</style>
