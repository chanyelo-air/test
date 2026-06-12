<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Folder, Document, Upload, Refresh, HomeFilled } from '@element-plus/icons-vue'
import { sftpApi, type SftpEntry } from '@/api'
import { useBrandingStore } from '@/stores/branding'
import { formatLocalDateTime } from '@/utils/datetime'
import { joinRemotePath, isSftpPathError, safeRemoteName, assertSafeRemotePath } from '@/utils/sftpPath'

const props = defineProps<{
  hostId: number
  hostName: string
}>()

const loading = ref(false)
const currentPath = ref('/')
const entries = ref<SftpEntry[]>([])
const parentPath = ref<string | null>(null)

const editorVisible = ref(false)
const editorPath = ref('')
const editorContent = ref('')
const editorLoading = ref(false)

const mkdirVisible = ref(false)
const mkdirName = ref('')

const branding = useBrandingStore()
const uploadInput = ref<HTMLInputElement | null>(null)
const uploading = ref(false)
const uploadPercent = ref(0)
const uploadFileName = ref('')
const uploadPhase = ref<'uploading' | 'processing' | 'done'>('uploading')

const uploadStatusLabel = computed(() => {
  if (uploadPhase.value === 'processing') return `正在写入远程服务器：${uploadFileName.value}`
  if (uploadPhase.value === 'done') return `上传完成：${uploadFileName.value}`
  return `正在上传：${uploadFileName.value}`
})

const uploadPercentLabel = computed(() => {
  if (uploadPhase.value === 'processing') return '写入中…'
  return `${uploadPercent.value}%`
})

const breadcrumbs = computed(() => {
  const parts = currentPath.value === '/' ? [] : currentPath.value.split('/').filter(Boolean)
  const crumbs = [{ label: '/', path: '/' }]
  let acc = ''
  for (const part of parts) {
    acc += `/${part}`
    crumbs.push({ label: part, path: acc })
  }
  return crumbs
})

function formatSize(size: number) {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

function formatTime(value?: string) {
  return formatLocalDateTime(value)
}

async function load(path = currentPath.value) {
  loading.value = true
  try {
    const safePath = assertSafeRemotePath(path)
    const { data } = await sftpApi.list(props.hostId, safePath)
    currentPath.value = data.path
    parentPath.value = data.parent
    entries.value = data.entries
  } catch (err: any) {
    if (isSftpPathError(err)) {
      ElMessage.warning(err.message)
      return
    }
    ElMessage.error(err?.response?.data?.detail || '加载目录失败')
  } finally {
    loading.value = false
  }
}

function openPath(path: string) {
  try {
    load(assertSafeRemotePath(path))
  } catch (err) {
    if (isSftpPathError(err)) ElMessage.warning(err.message)
  }
}

function goParent() {
  if (parentPath.value) load(parentPath.value)
}

function onRowDblClick(row: SftpEntry) {
  if (row.is_dir) {
    openPath(row.path)
  } else {
    downloadFile(row)
  }
}

async function downloadFile(row: SftpEntry) {
  try {
    const blob = await sftpApi.download(props.hostId, row.path)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = row.name
    a.click()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error('下载失败')
  }
}

async function openEditor(row: SftpEntry) {
  if (row.is_dir) return
  editorLoading.value = true
  editorVisible.value = true
  editorPath.value = row.path
  try {
    const { data } = await sftpApi.read(props.hostId, row.path)
    editorContent.value = data.content
  } catch (err: any) {
    editorVisible.value = false
    ElMessage.error(err?.response?.data?.detail || '无法读取文件')
  } finally {
    editorLoading.value = false
  }
}

async function saveEditor() {
  await sftpApi.write(props.hostId, editorPath.value, editorContent.value)
  ElMessage.success('已保存')
  editorVisible.value = false
  await load()
}

function triggerUpload() {
  uploadInput.value?.click()
}

async function onUploadChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const maxMb = branding.sftp_max_upload_mb || 8192
  const maxBytes = maxMb * 1024 * 1024
  if (file.size > maxBytes) {
    ElMessage.warning(`文件超过上限 ${maxMb}MB，请在全局配置中调整 SFTP 单文件上传上限`)
    input.value = ''
    return
  }
  uploading.value = true
  uploadPercent.value = 0
  uploadPhase.value = 'uploading'
  uploadFileName.value = file.name
  try {
    await sftpApi.uploadFile(
      props.hostId,
      currentPath.value,
      file,
      (percent, phase) => {
        uploadPercent.value = percent
        uploadPhase.value = phase
      },
      (receivedBytes) => {
        ElMessage.info(`从 ${formatSize(receivedBytes)} 续传 ${file.name}`)
      },
    )
    uploadPercent.value = 100
    uploadPhase.value = 'done'
    ElMessage.success('上传成功')
    await load()
  } catch (err: any) {
    if (isSftpPathError(err)) {
      ElMessage.warning(err.message)
      return
    }
    ElMessage.error(err?.response?.data?.detail || '上传失败，重新选择同一文件可续传')
  } finally {
    uploading.value = false
    uploadPercent.value = 0
    uploadPhase.value = 'uploading'
    uploadFileName.value = ''
    input.value = ''
  }
}

function openMkdir() {
  mkdirName.value = ''
  mkdirVisible.value = true
}

async function confirmMkdir() {
  if (!mkdirName.value.trim()) {
    ElMessage.warning('请输入目录名')
    return
  }
  try {
    const name = safeRemoteName(mkdirName.value.trim())
    await sftpApi.mkdir(props.hostId, currentPath.value, name)
    ElMessage.success('目录已创建')
    mkdirVisible.value = false
    await load()
  } catch (err: any) {
    if (isSftpPathError(err)) {
      ElMessage.warning(err.message)
      return
    }
    ElMessage.error(err?.response?.data?.detail || '创建目录失败')
  }
}

async function renameEntry(row: SftpEntry) {
  const { value } = await ElMessageBox.prompt('输入新名称', '重命名', {
    inputValue: row.name,
  })
  if (!value || value === row.name) return
  try {
    const newName = safeRemoteName(value.trim())
    const parent = row.path.slice(0, row.path.lastIndexOf('/')) || '/'
    const newPath = joinRemotePath(parent, newName)
    await sftpApi.rename(props.hostId, row.path, newPath)
    ElMessage.success('已重命名')
    await load()
  } catch (err: any) {
    if (isSftpPathError(err)) {
      ElMessage.warning(err.message)
      return
    }
    ElMessage.error(err?.response?.data?.detail || '重命名失败')
  }
}

watch(
  () => props.hostId,
  (id) => {
    if (id) {
      currentPath.value = '/'
      load('/')
    }
  },
  { immediate: true },
)

onMounted(() => {
  if (!branding.loaded) void branding.load()
})
</script>

<template>
  <div class="sftp-panel">
    <div class="toolbar">
      <el-breadcrumb separator="/">
        <el-breadcrumb-item v-for="crumb in breadcrumbs" :key="crumb.path">
          <a href="#" @click.prevent="openPath(crumb.path)">{{ crumb.label }}</a>
        </el-breadcrumb-item>
      </el-breadcrumb>
      <div class="toolbar-actions">
        <el-button :icon="HomeFilled" @click="openPath('/')">根目录</el-button>
        <el-button :disabled="!parentPath" @click="goParent">上级</el-button>
        <el-button :icon="Refresh" :loading="loading" @click="load()">刷新</el-button>
        <el-button @click="openMkdir">新建目录</el-button>
        <el-button type="primary" :icon="Upload" :disabled="uploading" @click="triggerUpload">上传</el-button>
        <input ref="uploadInput" type="file" class="hidden-input" :disabled="uploading" @change="onUploadChange" />
      </div>
    </div>

    <div v-if="uploading" class="upload-progress">
      <div class="upload-progress-meta">
        <span class="upload-progress-name">{{ uploadStatusLabel }}</span>
        <span class="upload-progress-percent">{{ uploadPercentLabel }}</span>
      </div>
      <el-progress
        :percentage="uploadPercent"
        :stroke-width="10"
        :show-text="false"
        :indeterminate="uploadPhase === 'processing'"
      />
    </div>

    <div class="table-wrap">
      <el-table v-loading="loading" :data="entries" stripe class="sftp-table" @row-dblclick="onRowDblClick">
      <el-table-column label="名称" min-width="220">
        <template #default="{ row }">
          <span class="file-name">
            <el-icon><Folder v-if="row.is_dir" /><Document v-else /></el-icon>
            {{ row.name }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="大小" width="100">
        <template #default="{ row }">{{ row.is_dir ? '-' : formatSize(row.size) }}</template>
      </el-table-column>
      <el-table-column label="修改时间" width="170">
        <template #default="{ row }">{{ formatTime(row.mtime) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="220" fixed="right">
        <template #default="{ row }">
          <el-button v-if="row.is_dir" link type="primary" @click="openPath(row.path)">打开</el-button>
          <template v-else>
            <el-button link type="primary" @click="downloadFile(row)">下载</el-button>
            <el-button link type="primary" @click="openEditor(row)">编辑</el-button>
          </template>
          <el-button link type="primary" @click="renameEntry(row)">重命名</el-button>
        </template>
      </el-table-column>
    </el-table>
    </div>
  </div>

  <el-dialog v-model="mkdirVisible" title="新建目录" width="400px">
    <el-input v-model="mkdirName" placeholder="目录名称" />
    <template #footer>
      <el-button @click="mkdirVisible = false">取消</el-button>
      <el-button type="primary" @click="confirmMkdir">创建</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="editorVisible" :title="`编辑 - ${editorPath}`" width="70%" top="5vh">
    <el-input
      v-loading="editorLoading"
      v-model="editorContent"
      type="textarea"
      :rows="22"
      class="editor-area"
    />
    <template #footer>
      <el-button @click="editorVisible = false">取消</el-button>
      <el-button type="primary" @click="saveEditor">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.sftp-panel {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  background: #fff;
  border-radius: 6px;
  padding: 12px;
}
.toolbar { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; flex-shrink: 0; }
.toolbar-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.sftp-table { width: 100%; }
.table-wrap { flex: 1; min-height: 0; overflow: hidden; }
.table-wrap :deep(.el-table) { height: 100%; }
.file-name { display: inline-flex; align-items: center; gap: 6px; }
.hidden-input { display: none; }
.upload-progress {
  flex-shrink: 0;
  padding: 10px 12px;
  background: #f0f9ff;
  border: 1px solid #bae6fd;
  border-radius: 6px;
}
.upload-progress-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 8px;
  font-size: 13px;
  color: #0369a1;
}
.upload-progress-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.upload-progress-percent {
  flex-shrink: 0;
  font-weight: 600;
}
.editor-area :deep(textarea) { font-family: Consolas, monospace; }
</style>
