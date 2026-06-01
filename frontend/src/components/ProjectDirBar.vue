<script setup lang="ts">
import { onMounted } from 'vue'
import { useProjectStore } from '@/stores/project'

defineProps<{
  compact?: boolean
}>()

const projectStore = useProjectStore()

onMounted(() => {
  if (!projectStore.projects.length) {
    void projectStore.fetchProjects()
  }
})
</script>

<template>
  <div class="dir-toolbar" :class="{ compact }">
    <span class="dir-label">当前项目</span>
    <el-select
      :model-value="projectStore.currentProjectId"
      placeholder="选择项目"
      style="width: 200px"
      @change="(id: number) => projectStore.setCurrentProject(id)"
    >
      <el-option v-for="p in projectStore.projects" :key="p.id" :label="p.name" :value="p.id" />
    </el-select>
    <span v-if="!projectStore.projects.length" class="dir-hint">请先在「全局配置 → 项目配置」中创建项目</span>
  </div>
</template>

<style scoped>
.dir-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
}
.dir-toolbar.compact {
  margin-bottom: 0;
}
.dir-label {
  font-size: 13px;
  color: var(--op-text-secondary);
  white-space: nowrap;
}
.dir-hint {
  font-size: 13px;
  color: var(--op-text-muted);
}
</style>
