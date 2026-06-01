<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import type { EnvDefinition } from '@/api'

const props = defineProps<{
  modelValue?: string | null
  disabled?: boolean
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const rows = ref<EnvDefinition[]>([])

function parseValue(raw: string | null | undefined): EnvDefinition[] {
  if (!raw) {
    return [
      { code: 'dev', label: '开发' },
      { code: 'test', label: '测试' },
      { code: 'prod', label: '生产' },
    ]
  }
  try {
    const data = JSON.parse(raw)
    if (!Array.isArray(data) || !data.length) throw new Error('empty')
    return data.map((item) => ({
      code: String(item.code || '').trim().toLowerCase(),
      label: String(item.label || '').trim(),
    }))
  } catch {
    return [
      { code: 'dev', label: '开发' },
      { code: 'test', label: '测试' },
      { code: 'prod', label: '生产' },
    ]
  }
}

function emitValue() {
  emit('update:modelValue', JSON.stringify(rows.value))
}

watch(
  () => props.modelValue,
  (value) => {
    rows.value = parseValue(value)
  },
  { immediate: true },
)

const canRemove = computed(() => rows.value.length > 1)

function addRow() {
  rows.value.push({ code: '', label: '' })
  emitValue()
}

function removeRow(index: number) {
  if (!canRemove.value) return
  rows.value.splice(index, 1)
  emitValue()
}

function onFieldChange() {
  emitValue()
}

function validateBeforeSave(): boolean {
  const seen = new Set<string>()
  for (const row of rows.value) {
    const code = row.code.trim().toLowerCase()
    const label = row.label.trim()
    if (!code) {
      ElMessage.warning('请填写环境标识')
      return false
    }
    if (!/^[a-z][a-z0-9_-]{0,31}$/.test(code)) {
      ElMessage.warning(`环境标识「${code}」无效，请使用小写字母开头`)
      return false
    }
    if (!label) {
      ElMessage.warning(`请填写环境「${code}」的显示名称`)
      return false
    }
    if (seen.has(code)) {
      ElMessage.warning(`环境标识「${code}」重复`)
      return false
    }
    seen.add(code)
    row.code = code
    row.label = label
  }
  emitValue()
  return true
}

defineExpose({ validateBeforeSave })
</script>

<template>
  <div class="env-definitions">
    <div v-for="(row, index) in rows" :key="index" class="env-def-row">
      <el-input
        v-model="row.code"
        placeholder="标识，如 dev"
        :disabled="disabled"
        style="width: 160px"
        @change="onFieldChange"
      />
      <el-input
        v-model="row.label"
        placeholder="显示名称，如 开发"
        :disabled="disabled"
        style="width: 180px"
        @change="onFieldChange"
      />
      <el-button v-if="canRemove && !disabled" link type="danger" @click="removeRow(index)">删除</el-button>
    </div>
    <el-button v-if="!disabled" plain :icon="Plus" @click="addRow">添加环境</el-button>
  </div>
</template>

<style scoped>
.env-definitions {
  display: flex;
  flex-direction: column;
  gap: 10px;
  width: 100%;
}
.env-def-row {
  display: flex;
  align-items: center;
  gap: 10px;
}
</style>
