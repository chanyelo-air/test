<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { settingsApi } from '@/api'
import { useBrandingStore } from '@/stores/branding'
import { sanitizeLogoUrl } from '@/utils/brandingText'

const props = defineProps<{
  modelValue?: string | null
  disabled?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string | null]
}>()

const branding = useBrandingStore()
const uploading = ref(false)
const removing = ref(false)

const previewUrl = computed(() => sanitizeLogoUrl(props.modelValue || branding.logo_url) || '')
const logoMaxMb = computed(() => branding.platform_logo_max_mb || 2)

watch(
  () => branding.logo_url,
  (url) => {
    if (url) emit('update:modelValue', url)
  },
)

async function onFileChange(uploadFile: { raw?: File }) {
  const file = uploadFile?.raw
  if (!file || props.disabled) return
  const maxBytes = logoMaxMb.value * 1024 * 1024
  if (file.size > maxBytes) {
    ElMessage.warning(`Logo 不能超过 ${logoMaxMb.value}MB`)
    return
  }
  uploading.value = true
  try {
    const { data } = await settingsApi.uploadLogo(file)
    branding.apply(data)
    emit('update:modelValue', data.logo_url || null)
    ElMessage.success('Logo 已上传')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '上传失败')
  } finally {
    uploading.value = false
  }
}

async function removeLogo() {
  if (props.disabled) return
  removing.value = true
  try {
    await settingsApi.deleteLogo()
    branding.logo_url = null
    emit('update:modelValue', null)
    ElMessage.success('Logo 已删除')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '删除失败')
  } finally {
    removing.value = false
  }
}
</script>

<template>
  <div class="logo-upload">
    <el-upload
      class="logo-uploader"
      :show-file-list="false"
      accept=".png,.jpg,.jpeg,.gif,.webp,.svg,.ico,image/*"
      :disabled="disabled || uploading"
      :auto-upload="false"
      :on-change="onFileChange"
    >
      <div v-if="previewUrl" class="logo-preview">
        <img :src="previewUrl" alt="平台 Logo" />
      </div>
      <div v-else class="logo-placeholder">
        <el-icon><Plus /></el-icon>
        <span>上传图标</span>
      </div>
    </el-upload>
    <div class="logo-actions">
      <el-button v-if="previewUrl && !disabled" :loading="removing" link type="danger" @click="removeLogo">
        删除图标
      </el-button>
      <span class="logo-hint">支持 PNG / JPG / SVG / WebP / ICO，不超过 {{ logoMaxMb }}MB</span>
    </div>
  </div>
</template>

<style scoped>
.logo-upload {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.logo-uploader :deep(.el-upload) {
  border: 1px dashed var(--el-border-color);
  border-radius: 10px;
  cursor: pointer;
  overflow: hidden;
  transition: border-color 0.2s;
}

.logo-uploader :deep(.el-upload:hover) {
  border-color: var(--el-color-primary);
}

.logo-preview,
.logo-placeholder {
  width: 72px;
  height: 72px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.logo-preview img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  display: block;
}

.logo-placeholder {
  flex-direction: column;
  gap: 4px;
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

.logo-actions {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.logo-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
