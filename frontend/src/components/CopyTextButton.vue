<script setup lang="ts">
import { DocumentCopy } from '@element-plus/icons-vue'
import { copyText } from '@/utils/clipboard'

const props = withDefaults(
  defineProps<{
    text: string | null | undefined
    label?: string
    link?: boolean
    size?: 'small' | 'default' | 'large'
  }>(),
  {
    label: '内容',
    link: true,
    size: 'small',
  },
)

async function onCopy() {
  await copyText(props.text || '', props.label)
}
</script>

<template>
  <el-button
    v-if="text"
    :link="link"
    type="primary"
    :size="size"
    :icon="DocumentCopy"
    @click.stop="onCopy"
  >
    复制
  </el-button>
</template>
