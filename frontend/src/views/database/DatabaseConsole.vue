<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, nextTick, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  CaretRight, Refresh, Back, Plus, Close, Download, Stopwatch,
  SortUp, SortDown, MagicStick, Search, DocumentCopy,
  Folder, Grid, Operation, RefreshLeft, Check,
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { databaseApi, type DatabaseInstanceSpec, type DatabaseQueryResult } from '@/api'
import { splitSqlStatements, formatSqlStatements, collectDeleteStatements } from '@/utils/sqlSplit'
import TableDataPanel from '@/views/database/TableDataPanel.vue'

import { EditorView, basicSetup } from 'codemirror'
import { drawSelection } from '@codemirror/view'
import { EditorState, Compartment } from '@codemirror/state'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { tags } from '@lezer/highlight'
import { sql } from '@codemirror/lang-sql'
import { keymap } from '@codemirror/view'
import { history, historyKeymap, defaultKeymap } from '@codemirror/commands'

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type CmView = any

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const canWrite = computed(() => auth.hasPermission('database:manage'))
const canQuery = computed(() => auth.hasPermission('database:query') || canWrite.value)
const canSubmitSqlTicket = computed(() => auth.hasPermission('sql_ticket:submit'))

const instance = ref<DatabaseInstanceSpec | null>(null)
const loading = ref(true)
const instanceId = computed(() => Number(route.params.id))

const MYSQL_SYSTEM_DBS = new Set(['information_schema', 'performance_schema', 'mysql', 'sys'])

const dbList = ref<string[]>([])
const activeDb = ref('')
const configuredDbName = ref('')
const isDbScoped = computed(() => !!configuredDbName.value.trim())
const treeRef = ref<{ setExpandedKeys?: (keys: string[]) => void } | null>(null)
const sideScrollRef = ref<{ wrapRef?: HTMLElement } | null>(null)
const treeSearch = ref('')
const treeData = ref<SchemaTreeNode[]>([])
const treeLoading = ref(false)
const tablesLoadingMore = ref(false)

interface SchemaTreeNode {
  id: string
  label: string
  type: 'database' | 'table' | 'column' | 'load-more'
  dbName?: string
  tableName?: string
  colType?: string
  isLeaf?: boolean
  children?: SchemaTreeNode[]
  columnsLoaded?: boolean
  tablesLoaded?: boolean
  tablesOffset?: number
  tablesTotal?: number
}

const sidebarWidth = ref(280)
const editorHeight = ref(240)
const resizing = ref<'sidebar' | 'editor' | null>(null)

const dataPanelVisible = ref(false)
const dataPanelTable = ref('')
const dataPanelTab = ref<'data' | 'structure' | 'indexes'>('data')

const txActive = ref(false)
const txLoading = ref(false)
const dataRefreshKey = ref(0)

function bumpDataRefresh() {
  dataRefreshKey.value++
}

const QUERY_PAGE_SIZE = 10
const QUERY_PAGE_SIZES = [10, 30, 50, 100]
const SCHEMA_TABLE_PAGE_SIZE = 50
let resultPageAbort: AbortController | null = null
let paginatingSizeChange = false

interface ResultPanel {
  id: number
  label: string
  sql: string
  result: DatabaseQueryResult | null
  sortColumn: number | null
  sortAsc: boolean
  page: number
  pageSize: number
  totalCache: number | null
  pageLoading: boolean
}

interface QueryTab {
  id: number
  title: string
  sql: string
  cmView: CmView | null
  executing: boolean
  results: ResultPanel[]
  activeResultId: number | null
}

let tabSeq = 0
let resultSeq = 0
const tabs = ref<QueryTab[]>([])
const activeTab = ref<number | null>(null)

const activeTabData = computed(() => tabs.value.find(t => t.id === activeTab.value))
const activeResult = computed(() => {
  const tab = activeTabData.value
  if (!tab) return null
  return tab.results.find(r => r.id === tab.activeResultId) ?? null
})

const dbTypeLabels: Record<string, string> = {
  mysql: 'MySQL', postgresql: 'PostgreSQL', redis: 'Redis', mongodb: 'MongoDB',
}

const sqlHints: Record<string, string> = {
  mysql: '-- 支持多语句，用分号分隔\nSELECT * FROM table_name LIMIT 100;',
  postgresql: '-- 支持多语句，用分号分隔\nSELECT * FROM table_name LIMIT 100;',
  redis: 'PING',
  mongodb: 'FIND collection_name {}',
}

const supportsSchemaBrowser = computed(() =>
  instance.value && ['mysql', 'postgresql', 'mongodb'].includes(instance.value.db_type),
)

const supportsMultiStatement = computed(() =>
  instance.value && ['mysql', 'postgresql'].includes(instance.value.db_type),
)

function makeLoadMoreNode(db: string, offset: number): SchemaTreeNode {
  return {
    id: `loadmore:${db}:${offset}`,
    label: '加载更多…',
    type: 'load-more',
    dbName: db,
    isLeaf: true,
  }
}

function makeTableNode(db: string, table: string): SchemaTreeNode {
  return {
    id: `tbl:${db}:${table}`,
    label: table,
    type: 'table',
    dbName: db,
    tableName: table,
    isLeaf: false,
  }
}

function makeDatabaseNode(db: string): SchemaTreeNode {
  return {
    id: `db:${db}`,
    label: db,
    type: 'database',
    dbName: db,
    isLeaf: false,
    tablesLoaded: false,
  }
}

function makeColumnNodes(
  db: string,
  table: string,
  columns: Array<{ name: string; type: string }>,
): SchemaTreeNode[] {
  return columns.map(col => ({
    id: `col:${db}:${table}:${col.name}`,
    label: col.name,
    type: 'column',
    dbName: db,
    tableName: table,
    colType: col.type,
    isLeaf: true,
  }))
}

function filterSchemaTree(nodes: SchemaTreeNode[], kw: string): SchemaTreeNode[] {
  if (!kw) return nodes
  const result: SchemaTreeNode[] = []
  for (const node of nodes) {
    if (node.type === 'load-more') continue
    if (node.type === 'column') {
      const text = `${node.label} ${node.colType || ''}`.toLowerCase()
      if (text.includes(kw)) result.push(node)
      continue
    }
    const children = node.children ? filterSchemaTree(node.children, kw) : []
    if (children.length || node.label.toLowerCase().includes(kw)) {
      result.push({
        ...node,
        children: children.length ? children : node.children,
      })
    }
  }
  return result
}

function findLoadMoreTarget(nodes: SchemaTreeNode[]): SchemaTreeNode | null {
  for (const node of nodes) {
    if (node.type === 'load-more') return node
    if (node.children?.length) {
      const found = findLoadMoreTarget(node.children)
      if (found) return found
    }
  }
  return null
}

async function fetchTableBatch(db: string, offset: number) {
  const { data: res } = await databaseApi.tables(instanceId.value, {
    offset,
    limit: SCHEMA_TABLE_PAGE_SIZE,
  })
  return {
    nodes: res.tables.map(t => makeTableNode(db, t)),
    hasMore: res.has_more,
    total: res.total,
    nextOffset: offset + res.tables.length,
  }
}

function appendTableBatch(
  target: SchemaTreeNode[] | undefined,
  db: string,
  batch: Awaited<ReturnType<typeof fetchTableBatch>>,
): SchemaTreeNode[] {
  const list = (target || []).filter(n => n.type !== 'load-more')
  list.push(...batch.nodes)
  if (batch.hasMore) list.push(makeLoadMoreNode(db, batch.nextOffset))
  return list
}

async function loadMoreTablesForDb(db: string, offset: number) {
  if (tablesLoadingMore.value) return
  tablesLoadingMore.value = true
  try {
    await selectDatabase(db)
    const batch = await fetchTableBatch(db, offset)
    if (isDbScoped.value) {
      treeData.value = appendTableBatch(treeData.value, db, batch)
    } else {
      const dbNode = findDbNode(treeData.value, db)
      if (!dbNode) return
      dbNode.children = appendTableBatch(dbNode.children, db, batch)
      dbNode.tablesOffset = batch.nextOffset
      dbNode.tablesTotal = batch.total
    }
    treeData.value = [...treeData.value]
  } catch {
    ElMessage.error('加载更多表失败')
  } finally {
    tablesLoadingMore.value = false
  }
}

function findDbNode(nodes: SchemaTreeNode[], db: string): SchemaTreeNode | null {
  for (const n of nodes) {
    if (n.type === 'database' && n.dbName === db) return n
    if (n.children?.length) {
      const found = findDbNode(n.children, db)
      if (found) return found
    }
  }
  return null
}

async function tryLoadMoreTablesFromScroll() {
  if (tablesLoadingMore.value || treeLoading.value) return
  const target = findLoadMoreTarget(treeData.value)
  if (!target?.dbName) return
  const offset = Number(target.id.split(':').pop() || '0')
  await loadMoreTablesForDb(target.dbName, offset)
}

function onSideScroll(payload: { scrollTop: number }) {
  const wrap = sideScrollRef.value?.wrapRef
  if (!wrap) return
  if (payload.scrollTop + wrap.clientHeight < wrap.scrollHeight - 48) return
  void tryLoadMoreTablesFromScroll()
}

const displayTree = computed(() =>
  filterSchemaTree(treeData.value, treeSearch.value.trim().toLowerCase()),
)

const treeSearchPlaceholder = computed(() =>
  isDbScoped.value ? '搜索表/字段…' : '搜索库/表/字段…',
)

const treeEmptyText = computed(() =>
  isDbScoped.value ? '暂无表' : '无数据库',
)

async function refreshSchemaTree() {
  await loadSchemaTree()
}

const QUERY_HISTORY_KEY = 'db_console_query_history'
const queryHistory = ref<string[]>([])
const historySearch = ref('')

const filteredHistory = computed(() => {
  const q = historySearch.value.trim().toLowerCase()
  if (!q) return queryHistory.value
  return queryHistory.value.filter(h => h.toLowerCase().includes(q))
})

function loadHistory() {
  try {
    const raw = sessionStorage.getItem(QUERY_HISTORY_KEY)
    queryHistory.value = raw ? JSON.parse(raw) : []
  } catch { queryHistory.value = [] }
}

function saveHistory(sql: string) {
  const trimmed = sql.trim()
  if (!trimmed) return
  let list = [trimmed, ...queryHistory.value.filter(h => h !== trimmed)]
  if (list.length > 50) list = list.slice(0, 50)
  queryHistory.value = list
  sessionStorage.setItem(QUERY_HISTORY_KEY, JSON.stringify(list))
}

function selectFromHistory(sql: string) {
  const tab = activeTabData.value || newTab()
  setTabSql(tab, sql)
}

async function onTableTxChanged() {
  await refreshTransactionStatus()
  bumpDataRefresh()
}

async function loadInstance() {
  if (!canQuery.value) {
    ElMessage.error('无 SQL 查询权限')
    router.push({ name: 'database-instances' })
    return
  }
  loading.value = true
  try {
    const { data } = await databaseApi.get(instanceId.value)
    instance.value = data
    configuredDbName.value = (data.db_name || '').trim()
    activeDb.value = configuredDbName.value
    if (supportsSchemaBrowser.value) {
      await loadSchemaTree()
    }
    await probeConnection(false)
    if (!tabs.value.length) newTab(sqlHints[data.db_type] || '')
    await refreshTransactionStatus()
  } catch {
    ElMessage.error('实例不存在')
    router.push({ name: 'database-instances' })
  } finally {
    loading.value = false
  }
}

async function probeConnection(showToast = true) {
  try {
    const { data } = await databaseApi.probe(instanceId.value)
    if (instance.value) instance.value.is_alive = data.is_alive
    if (showToast) {
      if (data.is_alive) ElMessage.success(`连接成功 (${data.duration_ms}ms)`)
      else ElMessage.error(`连接失败: ${data.error}`)
    }
  } catch {
    if (instance.value) instance.value.is_alive = false
  }
}

async function loadDatabases() {
  try {
    const { data } = await databaseApi.databases(instanceId.value)
    let list = data.databases
    if (isDbScoped.value) {
      list = [configuredDbName.value]
    } else if (instance.value?.db_type === 'mysql') {
      list = list.filter(d => !MYSQL_SYSTEM_DBS.has(d.toLowerCase()))
    }
    dbList.value = list
  } catch {
    dbList.value = isDbScoped.value ? [configuredDbName.value] : []
  }
}

async function selectDatabase(name: string) {
  if (isDbScoped.value && name !== configuredDbName.value) return
  if (activeDb.value === name) return
  activeDb.value = name
  await databaseApi.useDatabase(instanceId.value, name)
}

async function loadSchemaTree() {
  if (!supportsSchemaBrowser.value || !instance.value) return
  treeLoading.value = true
  try {
    if (isDbScoped.value) {
      const db = configuredDbName.value
      await selectDatabase(db)
      const batch = await fetchTableBatch(db, 0)
      treeData.value = appendTableBatch([], db, batch)
    } else {
      await loadDatabases()
      treeData.value = dbList.value.map(db => makeDatabaseNode(db))
    }
  } catch {
    ElMessage.error('加载目录树失败')
    treeData.value = []
  } finally {
    treeLoading.value = false
  }
}

async function onTreeNodeExpand(data: SchemaTreeNode) {
  if (data.type === 'database' && !data.tablesLoaded) {
    try {
      await selectDatabase(data.dbName!)
      const batch = await fetchTableBatch(data.dbName!, 0)
      data.tablesLoaded = true
      data.tablesOffset = batch.nextOffset
      data.tablesTotal = batch.total
      data.children = appendTableBatch([], data.dbName!, batch)
      treeData.value = [...treeData.value]
    } catch {
      ElMessage.error('加载表列表失败')
    }
    return
  }
  if (data.type !== 'table' || data.columnsLoaded) return
  try {
    await selectDatabase(data.dbName!)
    const { data: res } = await databaseApi.structure(instanceId.value, data.tableName!)
    data.columnsLoaded = true
    data.children = makeColumnNodes(data.dbName!, data.tableName!, res.columns || [])
    treeData.value = [...treeData.value]
  } catch {
    ElMessage.error('加载字段失败')
  }
}

function onTreeNodeClick(data: SchemaTreeNode) {
  if (data.type === 'load-more') {
    const offset = Number(data.id.split(':').pop() || '0')
    if (data.dbName) void loadMoreTablesForDb(data.dbName, offset)
    return
  }
  if (data.type === 'column') insertText(quoteColumn(data.label))
}

function onTreeNodeDblClick(data: SchemaTreeNode) {
  if (data.type === 'table' && data.tableName) openTableData(data.tableName)
  else if (data.type === 'column') insertText(quoteColumn(data.label))
}

async function showTableStructure(name: string) {
  openTablePanel(name, 'structure')
}

function openTableData(name: string) {
  openTablePanel(name, 'data')
}

function openTablePanel(name: string, tab: 'data' | 'structure' | 'indexes' = 'data') {
  if (!supportsSchemaBrowser.value) return
  dataPanelTable.value = name
  dataPanelTab.value = tab
  dataPanelVisible.value = true
}

async function refreshTransactionStatus() {
  if (!canWrite.value || !supportsMultiStatement.value) return
  try {
    const { data } = await databaseApi.transactionStatus(instanceId.value)
    txActive.value = data.active
  } catch {
    txActive.value = false
  }
}

async function confirmDeleteExecution(statements: string[]): Promise<boolean> {
  const deletes = collectDeleteStatements(statements)
  if (!deletes.length) return true
  const preview = deletes
    .map((s, i) => `${i + 1}. ${s.replace(/\s+/g, ' ').slice(0, 160)}${s.length > 160 ? '…' : ''}`)
    .join('\n')
  try {
    await ElMessageBox.confirm(
      `即将执行 ${deletes.length} 条 DELETE，变更在提交前不会生效。\n\n${preview}`,
      '确认删除',
      {
        type: 'warning',
        confirmButtonText: '确认执行',
        cancelButtonText: '取消',
        customClass: 'dms-delete-confirm',
      },
    )
    return true
  } catch {
    return false
  }
}

async function commitTransaction() {
  txLoading.value = true
  try {
    await ElMessageBox.confirm(
      '提交后，本次事务内的所有增删改将永久写入数据库，无法回滚。',
      '确认提交',
      { type: 'warning', confirmButtonText: '提交', cancelButtonText: '取消' },
    )
    const { data } = await databaseApi.commitTransaction(instanceId.value)
    txActive.value = data.active
    ElMessage.success('事务已提交，变更已生效')
    bumpDataRefresh()
  } catch (e: unknown) {
    if (e === 'cancel' || (e as { message?: string })?.message === 'cancel') return
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '提交失败')
  } finally {
    txLoading.value = false
  }
}

async function rollbackTransaction() {
  txLoading.value = true
  try {
    await ElMessageBox.confirm(
      '回滚将撤销本次事务内所有未提交的增删改，数据恢复到操作前状态。此操作不可撤销。',
      '确认回滚',
      { type: 'warning', confirmButtonText: '回滚', cancelButtonText: '取消' },
    )
    const { data } = await databaseApi.rollbackTransaction(instanceId.value)
    txActive.value = data.active
    ElMessage.success('已回滚，数据已恢复')
    bumpDataRefresh()
  } catch (e: unknown) {
    if (e === 'cancel' || (e as { message?: string })?.message === 'cancel') return
    const err = e as { response?: { data?: { detail?: string } }; message?: string }
    ElMessage.error(err?.response?.data?.detail || err?.message || '回滚失败')
  } finally {
    txLoading.value = false
  }
}

const langConf = new Compartment()

const wbSqlHighlight = HighlightStyle.define([
  { tag: tags.keyword, color: 'var(--wb-sql-keyword)' },
  { tag: tags.string, color: 'var(--wb-sql-string)' },
  { tag: tags.number, color: 'var(--wb-sql-number)' },
  { tag: tags.comment, color: 'var(--wb-sql-comment)' },
  { tag: tags.operator, color: 'var(--wb-sql-operator)' },
  { tag: tags.punctuation, color: 'var(--wb-sql-punctuation)' },
  { tag: tags.name, color: 'var(--wb-sql-name)' },
  { tag: tags.variableName, color: 'var(--wb-sql-name)' },
  { tag: tags.typeName, color: 'var(--wb-sql-type)' },
])

function createCmView(dom: HTMLElement, doc: string, tabId: number): EditorView {
  const state = EditorState.create({
    doc,
    extensions: [
      basicSetup,
      syntaxHighlighting(wbSqlHighlight),
      drawSelection(),
      langConf.of(sql()),
      history(),
      keymap.of([
        ...defaultKeymap,
        ...historyKeymap,
        { key: 'Ctrl-Enter', run: () => { activateTab(tabId); executeQuery('all'); return true } },
        { key: 'Cmd-Enter', run: () => { activateTab(tabId); executeQuery('all'); return true } },
        { key: 'F8', run: () => { activateTab(tabId); executeQuery('all'); return true } },
      ]),
      EditorView.updateListener.of((update) => {
        if (update.docChanged) {
          const tab = tabs.value.find(t => t.cmView === update.view)
          if (tab) tab.sql = update.state.doc.toString()
        }
      }),
      EditorView.contentAttributes.of({ 'aria-label': 'SQL 编辑器' }),
      EditorView.theme({
        '&': { height: '100%', backgroundColor: 'var(--wb-editor-bg)' },
        '.cm-scroller': { fontFamily: "'JetBrains Mono', 'Consolas', 'Courier New', monospace", fontSize: '13px', lineHeight: '1.55', color: 'var(--wb-editor-fg, var(--wb-text))' },
        '.cm-gutters': { backgroundColor: 'var(--wb-editor-gutter)', borderRight: '1px solid var(--wb-border)', color: 'var(--wb-text-muted)' },
        '.cm-activeLineGutter': { backgroundColor: 'transparent !important' },
        '.cm-activeLine': { backgroundColor: 'transparent !important' },
        '.cm-cursor': { borderLeftColor: 'var(--wb-accent)', borderLeftWidth: '2px' },
        '.cm-selectionBackground': { backgroundColor: 'var(--wb-editor-selection-strong) !important' },
        '&.cm-focused .cm-selectionBackground': { backgroundColor: 'var(--wb-editor-selection-strong) !important' },
        '.cm-content ::selection': { backgroundColor: 'var(--wb-editor-selection) !important' },
        '.cm-content': { caretColor: 'var(--wb-accent)', userSelect: 'text' },
        '.cm-line': { userSelect: 'text' },
      }),
    ],
  })
  return new EditorView({ state, parent: dom })
}

function newTab(sql = ''): QueryTab {
  tabSeq++
  const tab: QueryTab = {
    id: tabSeq,
    title: `SQL 窗口 ${tabSeq}`,
    sql,
    cmView: null,
    executing: false,
    results: [],
    activeResultId: null,
  }
  tabs.value.push(tab)
  activeTab.value = tab.id
  nextTick(() => mountCmForTab(tab))
  return tab
}

function mountCmForTab(tab: QueryTab) {
  const el = document.getElementById(`cm-${tab.id}`)
  if (!el || tab.cmView) return
  tab.cmView = createCmView(el, tab.sql, tab.id)
  tab.cmView.focus()
}

function closeTab(id: number) {
  const idx = tabs.value.findIndex(t => t.id === id)
  if (idx === -1) return
  tabs.value[idx].cmView?.destroy()
  tabs.value.splice(idx, 1)
  if (activeTab.value === id) {
    activeTab.value = tabs.value.length ? tabs.value[Math.min(idx, tabs.value.length - 1)].id : null
  }
  if (!tabs.value.length) newTab()
}

function activateTab(id: number) {
  activeTab.value = id
  nextTick(() => {
    const tab = tabs.value.find(t => t.id === id)
    if (tab && !tab.cmView) mountCmForTab(tab)
    else tab?.cmView?.focus()
  })
}

function createResultPanel(index: number, sql: string): ResultPanel {
  resultSeq++
  const preview = sql.replace(/\s+/g, ' ').slice(0, 36)
  return {
    id: resultSeq,
    label: `结果 ${index + 1}${preview ? `: ${preview}${sql.length > 36 ? '…' : ''}` : ''}`,
    sql,
    result: null,
    sortColumn: null,
    sortAsc: true,
    page: 1,
    pageSize: QUERY_PAGE_SIZE,
    totalCache: null,
    pageLoading: false,
  }
}

function showResultPagination(panel: ResultPanel): boolean {
  if (!panel.result?.success || panel.result.query_type !== 'select') return false
  if (panel.result.paginated) return resultPanelTotal(panel) > 0
  return panel.result.rows.length > panel.pageSize
}

async function loadResultPage(panel: ResultPanel, page: number, pageSize?: number) {
  resultPageAbort?.abort()
  const controller = new AbortController()
  resultPageAbort = controller
  const { signal } = controller

  panel.pageLoading = true
  panel.page = page
  if (pageSize) panel.pageSize = pageSize
  const offset = (panel.page - 1) * panel.pageSize
  const timeout = offset >= 10000 ? 120000 : offset >= 1000 ? 60000 : 30000

  try {
    const { data } = await databaseApi.query(instanceId.value, panel.sql, {
      page: panel.page,
      page_size: panel.pageSize,
      signal,
      timeout,
    })
    if (signal.aborted) return
    panel.result = data
    if (data.page) panel.page = data.page
    if (data.page_size) panel.pageSize = data.page_size
    if (data.total != null) panel.totalCache = data.total
    panel.sortColumn = null
  } catch (e: unknown) {
    if (signal.aborted) return
    const err = e as { response?: { data?: { detail?: string } }; message?: string; code?: string }
    if (err.code === 'ERR_CANCELED') return
    panel.result = {
      success: false, query_type: '', columns: [], rows: [], row_count: 0,
      affected_rows: null, duration_ms: 0, message: null,
      error: err?.response?.data?.detail || err?.message || '加载失败',
    }
  } finally {
    if (!signal.aborted) panel.pageLoading = false
  }
}

function pageForOffset(offset: number, pageSize: number, total: number): number {
  const page = Math.floor(offset / pageSize) + 1
  if (total > 0) {
    return Math.min(Math.max(1, page), Math.max(1, Math.ceil(total / pageSize)))
  }
  return Math.max(1, page)
}

function onResultPageChange(page: number) {
  const panel = activeResult.value
  if (!panel || panel.pageLoading || paginatingSizeChange) return
  if (page === panel.page && panel.result?.rows.length) return
  loadResultPage(panel, page)
}

function onResultPageSizeChange(size: number) {
  const panel = activeResult.value
  if (!panel || panel.pageLoading) return
  paginatingSizeChange = true
  const offset = (panel.page - 1) * panel.pageSize
  const total = resultPanelTotal(panel)
  const newPage = pageForOffset(offset, size, total)
  void loadResultPage(panel, newPage, size).finally(() => {
    nextTick(() => { paginatingSizeChange = false })
  })
}

function resultPanelTotal(panel: ResultPanel): number {
  return panel.totalCache ?? panel.result?.total ?? 0
}

function resultRowNo(panel: ResultPanel, rowIndex: number): number {
  return (panel.page - 1) * panel.pageSize + rowIndex + 1
}

function syncTabSqlFromEditor(tab: QueryTab): string {
  if (tab.cmView) {
    tab.sql = tab.cmView.state.doc.toString()
  }
  return tab.sql
}

function getSqlToExecute(tab: QueryTab, mode: 'all' | 'selection'): string {
  syncTabSqlFromEditor(tab)
  if (mode === 'selection' && tab.cmView) {
    const { from, to } = tab.cmView.state.selection.main
    const selected = tab.cmView.state.sliceDoc(from, to).trim()
    if (selected) return selected
  }
  return tab.sql.trim()
}

async function promptSqlTicket(sql: string) {
  if (!canSubmitSqlTicket.value || !instance.value) return
  try {
    await ElMessageBox.confirm('写操作需提交 SQL 工单，是否前往提交？', '需要审批', {
      confirmButtonText: '提交工单',
      cancelButtonText: '取消',
      type: 'warning',
    })
    router.push({
      path: '/tickets/sql-requests',
      query: {
        open: '1',
        instance_id: String(instance.value.id),
        project_id: String(instance.value.project_id),
        db_name: activeDb.value || instance.value.db_name || '',
        sql: sql.slice(0, 8000),
      },
    })
  } catch {
    /* cancelled */
  }
}

function gotoSqlTicketPage() {
  const tab = activeTabData.value
  const sql = tab ? getSqlToExecute(tab, 'all') : ''
  if (!instance.value) return
  router.push({
    path: '/tickets/sql-requests',
    query: {
      open: '1',
      instance_id: String(instanceId.value),
      project_id: String(instance.value.project_id),
      db_name: activeDb.value || instance.value.db_name || '',
      sql: sql.slice(0, 8000),
    },
  })
}

async function executeQuery(mode: 'all' | 'selection' = 'all') {
  const tab = activeTabData.value
  if (!tab) { newTab(); return }

  const raw = getSqlToExecute(tab, mode)
  if (!raw) {
    ElMessage.warning(mode === 'selection' ? '请先选中要执行的 SQL' : '请输入 SQL')
    return
  }

  const statements = supportsMultiStatement.value ? splitSqlStatements(raw) : [raw]
  if (!statements.length) {
    ElMessage.warning('请输入 SQL')
    return
  }

  if (canWrite.value && supportsMultiStatement.value) {
    const ok = await confirmDeleteExecution(statements)
    if (!ok) return
  }

  tab.executing = true
  tab.results = []
  saveHistory(raw)

  const panels = statements.map((stmt, i) => createResultPanel(i, stmt))
  tab.results = panels
  if (panels.length) tab.activeResultId = panels[0].id

  try {
    const { data } = await databaseApi.queryBatch(instanceId.value, statements, {
      page: 1,
      page_size: QUERY_PAGE_SIZE,
    })
    data.results.forEach((result, i) => {
      if (panels[i]) {
        panels[i].result = result
        if (result.page) panels[i].page = result.page
        if (result.page_size) panels[i].pageSize = result.page_size
        if (result.total != null) panels[i].totalCache = result.total
      }
    })
  } catch {
    for (let i = 0; i < statements.length; i++) {
      const stmt = statements[i]
      const panel = panels[i]
      if (!panel) continue
      try {
        const { data } = await databaseApi.query(instanceId.value, stmt, {
          page: 1,
          page_size: QUERY_PAGE_SIZE,
        })
        panel.result = data
        if (data.page) panel.page = data.page
        if (data.page_size) panel.pageSize = data.page_size
        if (data.total != null) panel.totalCache = data.total
      } catch (e: unknown) {
        const err = e as { response?: { data?: { detail?: string } }; message?: string }
        panel.result = {
          success: false, query_type: '', columns: [], rows: [], row_count: 0,
          affected_rows: null, duration_ms: 0, message: null,
          error: err?.response?.data?.detail || err?.message || '执行失败',
        }
      }
    }
  }
  tab.executing = false
  for (const panel of panels) {
    if (panel.result?.error?.includes('SQL 工单')) {
      await promptSqlTicket(panel.sql)
      break
    }
  }
  await refreshTransactionStatus()
  if (txActive.value) bumpDataRefresh()
}

function formatCurrentSql() {
  const tab = activeTabData.value
  if (!tab) return
  const raw = syncTabSqlFromEditor(tab)
  const formatted = formatSqlStatements(raw)
  setTabSql(tab, formatted)
  ElMessage.success('已格式化')
}

function toggleSort(colIdx: number) {
  const panel = activeResult.value
  if (!panel) return
  if (panel.sortColumn === colIdx) panel.sortAsc = !panel.sortAsc
  else { panel.sortColumn = colIdx; panel.sortAsc = true }
}

function sortedRows(panel: ResultPanel): unknown[][] {
  if (!panel.result?.rows || panel.sortColumn === null) return panel.result?.rows || []
  const col = panel.sortColumn
  const asc = panel.sortAsc
  return [...panel.result.rows].sort((a, b) => {
    const va = a[col]?.toString() ?? ''
    const vb = b[col]?.toString() ?? ''
    return asc ? va.localeCompare(vb) : vb.localeCompare(va)
  })
}

function exportCsv() {
  const panel = activeResult.value
  if (!panel?.result?.columns?.length) {
    ElMessage.warning('无数据可导出')
    return
  }
  const { columns, rows } = panel.result
  const header = columns.map(c => JSON.stringify(c)).join(',')
  const body = rows.map(row =>
    row.map(cell => cell === null || cell === undefined ? '' : JSON.stringify(String(cell))).join(','),
  ).join('\n')
  const blob = new Blob([`\uFEFF${header}\n${body}`], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `query_${Date.now()}.csv`
  a.click()
  URL.revokeObjectURL(url)
}

async function copyText(text: string, okMsg = '已复制') {
  if (!text) {
    ElMessage.warning('没有可复制的内容')
    return
  }
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
      ElMessage.success(okMsg)
      return
    }
    throw new Error('clipboard unavailable')
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.setAttribute('readonly', 'true')
    ta.style.position = 'fixed'
    ta.style.left = '-9999px'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    ta.setSelectionRange(0, text.length)
    let ok = false
    try {
      ok = document.execCommand('copy')
    } finally {
      document.body.removeChild(ta)
    }
    if (ok) ElMessage.success(okMsg)
    else ElMessage.error('复制失败，请手动选中后 Ctrl+C')
  }
}

async function copyEditorSql(mode: 'selection' | 'all' = 'selection') {
  const tab = activeTabData.value
  if (!tab) {
    ElMessage.warning('请先打开 SQL 窗口')
    return
  }
  if (!tab.cmView) {
    await nextTick()
    mountCmForTab(tab)
  }
  syncTabSqlFromEditor(tab)
  let text = ''
  if (mode === 'selection' && tab.cmView) {
    const { from, to } = tab.cmView.state.selection.main
    if (from !== to) text = tab.cmView.state.sliceDoc(from, to).trim()
  }
  if (!text) text = tab.sql.trim()
  await copyText(text, text && mode === 'selection' && tab.cmView && tab.cmView.state.selection.main.from !== tab.cmView.state.selection.main.to
    ? '已复制选中 SQL'
    : '已复制 SQL')
}

async function copyCell(val: unknown) {
  const text = val === null ? 'NULL' : val === undefined ? '' : String(val)
  await copyText(text)
}

function copyResultGrid() {
  const panel = activeResult.value
  if (!panel?.result?.columns?.length || !panel.result.rows?.length) {
    ElMessage.warning('无结果可复制')
    return
  }
  const { columns, rows } = panel.result
  const header = columns.join('\t')
  const body = rows.map(row =>
    row.map(cell => (cell === null || cell === undefined ? '' : String(cell))).join('\t'),
  ).join('\n')
  void copyText(`${header}\n${body}`, '已复制结果表')
}

function quoteTable(name: string): string {
  if (instance.value?.db_type === 'postgresql') return `"${name}"`
  if (instance.value?.db_type === 'mysql') return `\`${name}\``
  return name
}

function quoteColumn(name: string): string {
  if (instance.value?.db_type === 'postgresql') return `"${name}"`
  if (instance.value?.db_type === 'mysql') return `\`${name}\``
  return name
}

function setTabSql(tab: QueryTab, sql: string) {
  tab.sql = sql
  if (tab.cmView) {
    tab.cmView.dispatch({ changes: { from: 0, to: tab.cmView.state.doc.length, insert: sql } })
  }
}

function insertText(text: string) {
  const tab = activeTabData.value || newTab()
  const sep = tab.sql && !tab.sql.endsWith(' ') && !tab.sql.endsWith('\n') ? ' ' : ''
  setTabSql(tab, tab.sql + sep + text)
}

function dblClickTable(name: string) {
  const tab = activeTabData.value || newTab()
  if (instance.value?.db_type === 'mongodb') { setTabSql(tab, `FIND ${name} {}`); return }
  if (instance.value?.db_type === 'redis') { setTabSql(tab, `GET ${name}`); return }
  setTabSql(tab, `SELECT * FROM ${quoteTable(name)};`)
}

function goBack() {
  router.push({ name: 'database-instances' })
}

function startResize(kind: 'sidebar' | 'editor', e: MouseEvent) {
  resizing.value = kind
  e.preventDefault()
}

function onMouseMove(e: MouseEvent) {
  if (!resizing.value) return
  if (resizing.value === 'sidebar') {
    sidebarWidth.value = Math.max(200, Math.min(480, e.clientX))
  } else {
    const top = document.querySelector('.dms-workspace')?.getBoundingClientRect().top ?? 0
    editorHeight.value = Math.max(120, Math.min(window.innerHeight - 280, e.clientY - top - 88))
  }
}

function onMouseUp() {
  resizing.value = null
}

function handleKeydown(e: KeyboardEvent) {
  if (e.key === 'F8') { e.preventDefault(); executeQuery('all') }
}

onMounted(() => {
  loadInstance()
  loadHistory()
  document.addEventListener('keydown', handleKeydown)
  document.addEventListener('mousemove', onMouseMove)
  document.addEventListener('mouseup', onMouseUp)
})

onUnmounted(() => {
  document.removeEventListener('keydown', handleKeydown)
  document.removeEventListener('mousemove', onMouseMove)
  document.removeEventListener('mouseup', onMouseUp)
  tabs.value.forEach(t => t.cmView?.destroy())
})
</script>

<template>
  <div class="dms" v-loading="loading">
    <!-- 顶栏 -->
    <header class="dms-header">
      <div class="dms-header-left">
        <button class="dms-icon-btn" title="返回实例列表" @click="goBack">
          <el-icon><Back /></el-icon>
        </button>
        <div v-if="instance" class="dms-conn">
          <span class="dms-dot" :class="{ on: instance.is_alive }" />
          <strong>{{ instance.name }}</strong>
          <el-tag size="small" effect="plain">{{ dbTypeLabels[instance.db_type] }}</el-tag>
          <span class="dms-meta">{{ instance.host }}:{{ instance.port }}</span>
          <span v-if="activeDb" class="dms-meta">/ {{ activeDb }}</span>
        </div>
      </div>
      <div class="dms-header-right">
        <el-tag v-if="!canWrite" size="small" type="warning" effect="plain">只读</el-tag>
        <el-button size="small" text @click="probeConnection(true)">
          <el-icon><Refresh /></el-icon> 检测连接
        </el-button>
        <el-dropdown v-if="queryHistory.length" trigger="click">
          <el-button size="small" text><el-icon><Stopwatch /></el-icon> 历史</el-button>
          <template #dropdown>
            <div class="dms-history">
              <el-input v-model="historySearch" size="small" placeholder="搜索…" clearable />
              <div class="dms-history-list">
                <div v-for="h in filteredHistory" :key="h" class="dms-history-item" @click="selectFromHistory(h)">
                  <code>{{ h.slice(0, 100) }}{{ h.length > 100 ? '…' : '' }}</code>
                </div>
                <div v-if="!filteredHistory.length" class="dms-empty-hint">无匹配</div>
              </div>
            </div>
          </template>
        </el-dropdown>
      </div>
    </header>

    <div class="dms-body">
      <!-- 左侧目录树 -->
      <aside class="dms-side" :style="{ width: sidebarWidth + 'px' }">
        <template v-if="supportsSchemaBrowser">
          <div class="dms-side-head">
            <span class="dms-side-title">{{ isDbScoped ? configuredDbName : '数据库对象' }}</span>
            <el-button :icon="Refresh" link :loading="treeLoading" title="刷新" @click="refreshSchemaTree" />
          </div>
          <div class="dms-side-search">
            <el-input
              v-model="treeSearch"
              :prefix-icon="Search"
              :placeholder="treeSearchPlaceholder"
              clearable
            />
          </div>
          <el-scrollbar ref="sideScrollRef" v-loading="treeLoading" class="dms-side-scroll" @scroll="onSideScroll">
            <el-tree
              ref="treeRef"
              :data="displayTree"
              node-key="id"
              highlight-current
              :expand-on-click-node="false"
              class="dms-el-tree"
              @node-click="onTreeNodeClick"
              @node-expand="onTreeNodeExpand"
            >
              <template #default="{ data }">
                <div
                  class="dms-tree-row"
                  :class="[`dms-tree-row--${data.type}`, { 'dms-tree-row--loading': data.type === 'load-more' && tablesLoadingMore }]"
                  @dblclick.stop="data.type !== 'load-more' && onTreeNodeDblClick(data)"
                >
                  <el-icon v-if="data.type === 'database'"><Folder /></el-icon>
                  <el-icon v-else-if="data.type === 'table'"><Grid /></el-icon>
                  <el-icon v-else-if="data.type === 'load-more'"><Refresh /></el-icon>
                  <el-icon v-else><Operation /></el-icon>
                  <span class="dms-tree-label">{{ data.label }}</span>
                  <span v-if="data.colType" class="dms-col-type">{{ data.colType }}</span>
                  <template v-if="data.type === 'table'">
                    <button class="dms-mini-btn" title="浏览数据" @click.stop="openTableData(data.tableName!)">数据</button>
                    <button class="dms-mini-btn" title="生成 SQL" @click.stop="dblClickTable(data.tableName!)">SQL</button>
                    <button class="dms-mini-btn" title="结构" @click.stop="showTableStructure(data.tableName!)">结构</button>
                  </template>
                </div>
              </template>
            </el-tree>
            <el-empty
              v-if="!treeLoading && !displayTree.length"
              :description="treeEmptyText"
              :image-size="64"
            />
          </el-scrollbar>
        </template>

        <div v-else class="dms-side-body dms-cmd-hint">
          <p>命令示例</p>
          <template v-if="instance?.db_type === 'redis'">
            <code>PING</code><code>KEYS *</code><code>GET key</code>
          </template>
          <template v-else-if="instance?.db_type === 'mongodb'">
            <code>FIND collection {}</code><code>COUNT collection</code>
          </template>
        </div>
      </aside>

      <div class="dms-resizer-v" @mousedown="startResize('sidebar', $event)" />

      <!-- 右侧工作区 -->
      <main class="dms-workspace">
        <!-- SQL 窗口 Tab -->
        <div class="dms-win-tabs">
          <div
            v-for="tab in tabs" :key="tab.id"
            class="dms-win-tab"
            :class="{ active: tab.id === activeTab, running: tab.executing }"
            @click="activateTab(tab.id)"
          >
            <span>{{ tab.title }}</span>
            <el-icon v-if="tabs.length > 1" class="dms-close" @click.stop="closeTab(tab.id)"><Close /></el-icon>
          </div>
          <button class="dms-win-add" title="新建 SQL 窗口" @click="newTab()">
            <el-icon><Plus /></el-icon>
          </button>
        </div>

        <!-- 工具栏 -->
        <div class="dms-toolbar">
          <el-button type="primary" size="small" :icon="CaretRight" :loading="activeTabData?.executing" @click="executeQuery('all')">
            执行
          </el-button>
          <el-button v-if="canSubmitSqlTicket" size="small" @click="gotoSqlTicketPage">SQL 工单</el-button>
          <el-button size="small" :disabled="activeTabData?.executing" @click="executeQuery('selection')">
            执行选中
          </el-button>
          <el-button size="small" :icon="DocumentCopy" @click="copyEditorSql('selection')">复制 SQL</el-button>
          <el-button size="small" :icon="DocumentCopy" @click="copyEditorSql('all')">复制全部</el-button>
          <el-button v-if="supportsMultiStatement" size="small" :icon="MagicStick" @click="formatCurrentSql">
            格式化
          </el-button>
          <template v-if="canWrite && supportsMultiStatement && txActive">
            <el-divider direction="vertical" />
            <el-tag type="warning" size="small" effect="dark">未提交 · 回滚可恢复数据</el-tag>
            <el-button size="small" type="success" :icon="Check" :loading="txLoading" @click="commitTransaction">
              提交
            </el-button>
            <el-button size="small" type="danger" :icon="RefreshLeft" :loading="txLoading" @click="rollbackTransaction">
              回滚
            </el-button>
          </template>
          <el-button size="small" :icon="Plus" @click="newTab()">新窗口</el-button>
          <span class="dms-toolbar-hint">在文本区拖选可多行 · Shift+方向键扩展 · Ctrl+C 复制</span>
        </div>

        <!-- 编辑器 + 结果 -->
        <template v-for="tab in tabs" :key="'body-' + tab.id">
          <div v-show="tab.id === activeTab" class="dms-editor-area">
            <div class="dms-editor" :style="{ height: editorHeight + 'px' }">
              <div :id="`cm-${tab.id}`" class="dms-cm" />
            </div>

            <div class="dms-resizer-h" @mousedown="startResize('editor', $event)" />

            <!-- 结果 Tab -->
            <div class="dms-result-area">
              <div v-if="tab.results.length" class="dms-result-tabs">
                <div
                  v-for="rp in tab.results" :key="rp.id"
                  class="dms-result-tab"
                  :class="{ active: tab.activeResultId === rp.id, err: rp.result && !rp.result.success }"
                  @click="tab.activeResultId = rp.id"
                >
                  {{ rp.label }}
                </div>
              </div>

              <template v-if="activeResult && tab.id === activeTab">
                <div class="dms-result-bar">
                  <template v-if="activeResult.result">
                    <span v-if="activeResult.result.success && activeResult.result.query_type === 'select'" class="dms-stat ok">
                      <template v-if="activeResult.result.paginated && resultPanelTotal(activeResult) > 0">
                        共 {{ resultPanelTotal(activeResult) }} 行 · 第 {{ activeResult.page }} 页
                      </template>
                      <template v-else>
                        {{ activeResult.result.row_count }} 行
                      </template>
                      · {{ activeResult.result.duration_ms }}ms
                    </span>
                    <span v-else-if="activeResult.result.success" class="dms-stat ok">
                      {{ activeResult.result.message || '成功' }} · {{ activeResult.result.duration_ms }}ms
                    </span>
                    <span v-else class="dms-stat err">失败 · {{ activeResult.result.duration_ms }}ms</span>
                  </template>
                  <span v-else-if="tab.executing" class="dms-stat">执行中…</span>
                  <div class="dms-spacer" />
                  <el-button
                    v-if="activeResult.result?.success && activeResult.result.query_type === 'select' && activeResult.result.columns.length"
                    size="small" text :icon="DocumentCopy" @click="copyResultGrid"
                  >复制结果</el-button>
                  <el-button
                    v-if="activeResult.result?.success && activeResult.result.query_type === 'select' && activeResult.result.columns.length"
                    size="small" text :icon="Download" @click="exportCsv"
                  >导出当前页 CSV</el-button>
                </div>

                <div v-if="activeResult.result && !activeResult.result.success" class="dms-err">
                  <pre>{{ activeResult.result.error }}</pre>
                </div>

                <div
                  v-else-if="activeResult.result?.query_type === 'select'"
                  class="dms-grid-wrap"
                  v-loading="activeResult.pageLoading"
                >
                  <table v-if="activeResult.result.columns.length" class="dms-grid">
                    <thead>
                      <tr>
                        <th class="dms-rn">#</th>
                        <th
                          v-for="(col, ci) in activeResult.result.columns" :key="col"
                          class="dms-th" @click="toggleSort(ci)"
                        >
                          {{ col }}
                          <el-icon v-if="activeResult.sortColumn === ci" :size="12">
                            <SortUp v-if="activeResult.sortAsc" /><SortDown v-else />
                          </el-icon>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr v-for="(row, ri) in sortedRows(activeResult)" :key="ri">
                        <td class="dms-rn">{{ resultRowNo(activeResult, ri) }}</td>
                        <td v-for="(cell, ci) in row" :key="ci" @dblclick="copyCell(cell)" title="可选中复制，双击复制单元格">
                          <span :class="{ 'dms-null': cell === null || cell === undefined }">
                            {{ cell === null ? 'NULL' : cell === undefined ? '' : cell }}
                          </span>
                        </td>
                      </tr>
                    </tbody>
                  </table>
                  <div v-else class="dms-empty-hint">无返回数据</div>
                </div>
                <div
                  v-if="activeResult.result?.query_type === 'select' && showResultPagination(activeResult)"
                  class="dms-result-pager"
                >
                  <el-pagination
                    :current-page="activeResult.page"
                    :page-size="activeResult.pageSize"
                    :total="resultPanelTotal(activeResult)"
                    :page-sizes="QUERY_PAGE_SIZES"
                    :pager-count="7"
                    :disabled="activeResult.pageLoading"
                    background
                    layout="total, sizes, prev, pager, next, jumper"
                    @current-change="onResultPageChange"
                    @size-change="onResultPageSizeChange"
                  />
                </div>

                <div v-else-if="activeResult.result && activeResult.result.query_type !== 'select'" class="dms-ok-msg">
                  {{ activeResult.result.message || '执行成功' }}
                </div>
              </template>

              <div v-else-if="!tab.executing" class="dms-result-idle">
                <el-icon :size="40" class="dms-idle-icon"><Grid /></el-icon>
                <p>执行 SQL 后在此显示结果</p>
                <p v-if="supportsMultiStatement" class="dms-idle-tip">支持一次执行多条语句，用分号分隔</p>
              </div>
            </div>
          </div>
        </template>
      </main>
    </div>

    <TableDataPanel
      v-model:visible="dataPanelVisible"
      :instance-id="instanceId"
      :table-name="dataPanelTable"
      :initial-tab="dataPanelTab"
      :can-edit="canWrite"
      :tx-active="txActive"
      :data-refresh-key="dataRefreshKey"
      @tx-changed="onTableTxChanged"
    />
  </div>
</template>

<style scoped>
.dms {
  height: calc(100vh - var(--op-layout-padding, 28px) * 2 - 64px);
  min-height: 520px;
  display: flex;
  flex-direction: column;
  background: transparent;
  font-size: 13px;
  color: var(--wb-text);
  border-radius: var(--op-radius-xl, 18px);
  overflow: hidden;
  border: 1px solid var(--op-glass-border);
  box-shadow: var(--op-shadow);
}

.dms-header,
.dms-win-tabs,
.dms-toolbar,
.dms-result-tabs,
.dms-result-bar,
.dms-side-head,
.dms-result-tab {
  user-select: none;
}

/* ── Header ── */
.dms-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 48px;
  padding: 0 16px;
  background: var(--wb-terminal-chrome);
  color: #fff;
  flex-shrink: 0;
  box-shadow: none;
}
.dms-header-left, .dms-header-right { display: flex; align-items: center; gap: 10px; }
.dms-header-right :deep(.el-button) { color: rgba(255,255,255,.9); }
.dms-header-right :deep(.el-tag) { border-color: rgba(255,255,255,.3); color: #fff; background: rgba(255,255,255,.15); }
.dms-icon-btn {
  display: flex; align-items: center; justify-content: center;
  width: 32px; height: 32px; border: none; border-radius: var(--op-radius, 2px);
  background: rgba(255,255,255,.12); color: #fff; cursor: pointer;
}
.dms-icon-btn:hover { background: rgba(255,255,255,.22); }
.dms-conn { display: flex; align-items: center; gap: 8px; }
.dms-conn strong { font-size: 14px; }
.dms-conn :deep(.el-tag) { background: rgba(255,255,255,.2); border: none; color: #fff; }
.dms-dot { width: 8px; height: 8px; border-radius: 50%; background: #ff7875; }
.dms-dot.on { background: #73d13d; }
.dms-meta { opacity: .75; font-size: 12px; font-family: monospace; }

/* ── Body ── */
.dms-body { flex: 1; display: flex; overflow: hidden; }

/* ── Sidebar ── */
.dms-side {
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  background: var(--wb-surface);
  border-right: 1px solid var(--wb-border);
  backdrop-filter: blur(12px);
}
.dms-side-head {
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px 8px;
}
.dms-side-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--wb-text);
}
.dms-side-search {
  flex-shrink: 0;
  padding: 0 12px 10px;
}
.dms-side-scroll {
  flex: 1;
  min-height: 0;
  padding: 0 8px 12px;
}
.dms-el-tree {
  background: transparent;
  color: var(--wb-text);
  --el-tree-node-hover-bg-color: var(--wb-tree-hover, var(--wb-hover-strong));
}
.dms-el-tree :deep(.el-tree-node__content) {
  height: auto;
  min-height: 28px;
  padding: 2px 4px;
  color: var(--wb-text);
  border-radius: 6px;
}
.dms-el-tree :deep(.el-tree-node__content:hover) {
  background-color: var(--wb-tree-hover, var(--wb-hover-strong)) !important;
  color: var(--wb-text) !important;
}
.dms-el-tree :deep(.el-tree-node.is-current > .el-tree-node__content),
.dms-el-tree :deep(.el-tree--highlight-current .el-tree-node.is-current > .el-tree-node__content) {
  background-color: var(--wb-tree-current, var(--wb-hover-strong)) !important;
  color: var(--wb-text) !important;
}
.dms-tree-row {
  display: flex; align-items: center; gap: 4px;
  flex: 1; min-width: 0; font-size: 12px;
}
.dms-tree-row--column { color: var(--wb-text-secondary); }
.dms-tree-label { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dms-col-type { font-size: 10px; color: var(--wb-text-hint); font-family: monospace; flex-shrink: 0; }
.dms-mini-btn {
  border: none; background: none; font-size: 10px; color: var(--wb-text-muted);
  cursor: pointer; padding: 2px 4px; border-radius: 3px; flex-shrink: 0;
}
.dms-mini-btn:hover { background: var(--wb-hover); color: var(--wb-accent); }
.dms-cmd-hint { padding: 12px; line-height: 2; color: var(--wb-text-secondary); }
.dms-cmd-hint code { display: block; background: var(--wb-cmd-code-bg); padding: 4px 8px; border-radius: 4px; font-size: 12px; color: var(--wb-text); }

/* ── Resizers ── */
.dms-resizer-v {
  width: 4px; cursor: col-resize; background: transparent; flex-shrink: 0;
  transition: background .15s;
}
.dms-resizer-v:hover { background: var(--wb-accent); }
.dms-resizer-h {
  height: 4px; cursor: row-resize; background: var(--wb-resizer); flex-shrink: 0;
  transition: background .15s;
}
.dms-resizer-h:hover { background: var(--wb-accent); }

/* ── Workspace ── */
.dms-workspace { flex: 1; display: flex; flex-direction: column; overflow: hidden; min-width: 0; }

.dms-win-tabs {
  display: flex; align-items: flex-end;
  background: var(--wb-surface-tab); padding: 6px 6px 0; gap: 2px; flex-shrink: 0;
}
.dms-win-tab {
  display: flex; align-items: center; gap: 6px;
  padding: 7px 14px; border-radius: var(--op-radius, 2px) var(--op-radius, 2px) 0 0;
  background: var(--wb-surface-tab-inactive); color: var(--wb-text-secondary); font-size: 12px;
  cursor: pointer; max-width: 160px;
}
.dms-win-tab.active {
  background: var(--wb-surface);
  color: var(--wb-accent);
  font-weight: 600;
  box-shadow: inset 0 -2px 0 var(--wb-accent), 0 0 12px var(--wb-green-dim);
}
.dms-win-tab.running { opacity: .7; }
.dms-win-tab span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dms-close { font-size: 12px; opacity: .5; }
.dms-close:hover { opacity: 1; }
.dms-win-add {
  display: flex; align-items: center; justify-content: center;
  width: 28px; height: 28px; margin-bottom: 2px;
  border: none; background: transparent; cursor: pointer;
  color: var(--wb-text-secondary); border-radius: 4px;
}
.dms-win-add:hover { background: var(--wb-hover); color: var(--wb-accent); }

.dms-toolbar {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 12px;
  background: var(--wb-surface);
  border-bottom: 1px solid var(--wb-border-subtle);
  flex-shrink: 0;
  backdrop-filter: blur(8px);
}
.dms-toolbar-hint { margin-left: auto; font-size: 11px; color: var(--wb-text-hint); }

.dms-editor-area { flex: 1; display: flex; flex-direction: column; overflow: hidden; }
.dms-editor-area,
.dms-result-area,
.dms-grid-wrap {
  user-select: text;
  -webkit-user-select: text;
}

.dms-editor { flex-shrink: 0; background: var(--wb-surface); overflow: hidden; user-select: text; }
.dms-cm { height: 100%; user-select: text; }
.dms-cm :deep(.cm-editor),
.dms-cm :deep(.cm-scroller),
.dms-cm :deep(.cm-content),
.dms-cm :deep(.cm-line) {
  user-select: text;
  -webkit-user-select: text;
  cursor: text;
}
.dms-cm :deep(.cm-activeLine),
.dms-cm :deep(.cm-activeLineGutter) {
  background: transparent !important;
}
.dms-cm :deep(.cm-selectionBackground) {
  background: var(--wb-editor-selection-strong) !important;
}

.dms-result-area {
  flex: 1; display: flex; flex-direction: column;
  background: var(--wb-surface); overflow: hidden; min-height: 0;
}
.dms-result-tabs {
  display: flex; gap: 0; border-bottom: 1px solid var(--wb-border-subtle);
  background: var(--wb-surface-muted); flex-shrink: 0; overflow-x: auto;
}
.dms-result-tab {
  padding: 6px 14px; font-size: 11px; cursor: pointer;
  border-right: 1px solid var(--wb-border-subtle); color: var(--wb-text-secondary);
  white-space: nowrap; max-width: 220px;
  overflow: hidden; text-overflow: ellipsis;
}
.dms-result-tab.active {
  background: var(--wb-surface);
  color: var(--wb-accent);
  border-bottom: 2px solid var(--wb-accent);
  margin-bottom: -1px;
  font-weight: 600;
}
.dms-result-tab.err { color: #f56c6c; }

.dms-result-bar {
  display: flex; align-items: center; padding: 6px 12px;
  border-bottom: 1px solid var(--wb-border-subtle); flex-shrink: 0;
}
.dms-stat { font-size: 12px; color: var(--wb-text-muted); }
.dms-stat.ok { color: #22c55e; }
.dms-stat.err { color: #f87171; }
.dms-spacer { flex: 1; }

.dms-err { padding: 12px 16px; background: var(--wb-error-bg); flex-shrink: 0; user-select: text; }
.dms-err pre {
  margin: 0; font-family: monospace; font-size: 12px;
  color: #f87171; white-space: pre-wrap; word-break: break-all;
  user-select: text;
}
.dms-ok-msg { padding: 16px; color: #52c41a; user-select: text; }

.dms-grid-wrap { flex: 1; min-height: 0; overflow: auto; }
.dms-result-pager {
  flex-shrink: 0;
  display: flex;
  justify-content: flex-end;
  padding: 8px 12px;
  border-top: 1px solid var(--wb-border-subtle);
  background: var(--wb-surface-muted);
}
.dms-result-pager :deep(.el-pagination) {
  --el-pagination-bg-color: var(--wb-pager-bg, var(--wb-surface-muted));
  --el-pagination-text-color: var(--wb-text);
  --el-pagination-button-color: var(--wb-text);
  --el-pagination-button-bg-color: var(--wb-pager-bg, var(--wb-surface-muted));
  --el-pagination-button-disabled-color: var(--wb-text-hint);
  --el-pagination-button-disabled-bg-color: var(--wb-surface-muted);
  --el-pagination-hover-color: var(--wb-accent);
}
.dms-result-pager :deep(.el-pagination.is-background .btn-prev),
.dms-result-pager :deep(.el-pagination.is-background .btn-next),
.dms-result-pager :deep(.el-pagination.is-background .el-pager li) {
  background-color: var(--wb-pager-bg, var(--wb-surface-muted)) !important;
  color: var(--wb-text) !important;
}
.dms-result-pager :deep(.el-pagination.is-background .el-pager li.is-active) {
  background-color: var(--wb-pager-active, var(--wb-accent)) !important;
  color: #fff !important;
}
.dms-result-pager :deep(.el-pagination__total),
.dms-result-pager :deep(.el-pagination__jump) {
  color: var(--wb-text-secondary);
}
.dms-result-pager :deep(.el-select .el-input__wrapper) {
  background: var(--wb-surface) !important;
  box-shadow: 0 0 0 1px var(--wb-border) inset !important;
}
.dms-result-pager :deep(.el-select .el-input__inner) {
  color: var(--wb-text) !important;
}
.dms-tree-row--load-more { color: var(--wb-accent); cursor: pointer; }
.dms-tree-row--load-more:hover { background: var(--wb-hover-strong); }
.dms-tree-row--loading { opacity: 0.6; pointer-events: none; }
.dms-grid { border-collapse: collapse; width: max-content; min-width: 100%; font-size: 12px; color: var(--wb-text); }
.dms-grid th {
  position: sticky; top: 0; z-index: 1;
  background: var(--wb-grid-header); padding: 6px 10px; text-align: left;
  font-weight: 600; color: var(--wb-text-secondary); border-bottom: 2px solid var(--wb-grid-border);
  white-space: nowrap; cursor: pointer; user-select: none;
}
.dms-grid th:hover { background: var(--wb-grid-header-hover); }
.dms-grid td {
  padding: 4px 10px; border-bottom: 1px solid var(--wb-grid-row-border);
  max-width: 320px; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; cursor: text; font-family: monospace;
  color: var(--wb-grid-cell, var(--wb-text));
  user-select: text;
}
.dms-grid td span {
  user-select: text;
  -webkit-user-select: text;
}
.dms-grid tbody tr:hover { background: var(--wb-grid-row-hover); }
.dms-rn { width: 40px; text-align: right !important; color: var(--wb-text-hint) !important; cursor: default !important; }
.dms-null { color: var(--wb-text-hint); font-style: italic; }

.dms-result-idle {
  flex: 1; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 8px; color: var(--wb-text-hint);
}
.dms-idle-icon { color: var(--wb-accent); opacity: 0.5; }
.dms-result-idle p { margin: 0; }
.dms-idle-tip { font-size: 11px; }

.dms-empty-hint { text-align: center; padding: 12px; color: var(--wb-text-hint); font-size: 12px; }

.dms-history { width: 400px; max-height: 360px; display: flex; flex-direction: column; padding: 8px; }
.dms-history-list { overflow-y: auto; margin-top: 8px; }
.dms-history-item {
  padding: 8px; cursor: pointer; border-bottom: 1px solid var(--wb-grid-row-border); font-size: 12px;
  user-select: text;
}
.dms-history-item:hover { background: var(--wb-hover); }
.dms-history-item code { word-break: break-all; color: var(--wb-text); user-select: text; }
</style>
