<script setup lang="ts">
import { computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useProjectStore } from '@/stores/project'
import ProjectDirBar from '@/components/ProjectDirBar.vue'
import { SwitchButton, User } from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()
const projectStore = useProjectStore()

onMounted(() => {
  branding.load()
  if (auth.isLoggedIn) {
    auth.fetchMenus()
    projectStore.fetchProjects()
  }
})

watch(
  () => auth.isLoggedIn,
  (loggedIn) => {
    if (loggedIn) void projectStore.fetchProjects()
  },
)

const activeMenu = computed(() => route.path)

const PAGE_TITLES: Record<string, string> = {
  '/dashboard': '总览',
  '/profile': '个人资料',
  '/cmdb/tree': '资产目录',
  '/cmdb/credentials': '凭证管理',
  '/cmdb/registries': '仓库密钥',
  '/projects/apps': '应用列表',
  '/projects/envs': '任务配置',
  '/projects/list': '应用列表',
  '/projects/pipeline': '发布流水线',
  '/ops/jobs': '批量作业',
  '/ops/job-schedules': '定时作业',
  '/security/sessions': '会话审计录像',
  '/security/dangerous-rules': '危险命令规则',
  '/tickets/access-requests': '权限工单',
  '/system/users': '用户管理',
  '/system/roles': '角色权限',
  '/system/settings': '全局配置',
  '/system/job-marketplace': '模板市场',
  '/system/asset-grants': '资产授权',
  '/system/audit-logs': '审计日志',
}

const pageTitle = computed(() => PAGE_TITLES[route.path] || branding.name)

/** 系统管理、安全审计、工单为全局视图，不按项目隔离 */
const showProjectDirBar = computed(
  () =>
    !route.path.startsWith('/system') &&
    !route.path.startsWith('/security') &&
    !route.path.startsWith('/tickets'),
)

const viewKey = computed(() =>
  showProjectDirBar.value ? (projectStore.currentProjectId ?? 'none') : route.path,
)

watch(
  () => route.path,
  () => {
    const title = PAGE_TITLES[route.path]
    branding.applyDocumentTitle(title)
  },
  { immediate: true },
)

const userInitial = computed(() => {
  const name = auth.user?.display_name || auth.user?.username || '?'
  return name.charAt(0).toUpperCase()
})

function logout() {
  void auth.logout().then(() => router.push('/login'))
}

function goProfile() {
  router.push('/profile')
}
</script>

<template>
  <el-container class="layout">
    <el-aside width="232px" class="aside">
      <div class="logo">
        <div class="logo-mark">
          <img v-if="branding.safeLogoUrl" :src="branding.safeLogoUrl" alt="" class="logo-img" />
          <span v-else>{{ branding.logo_abbr }}</span>
        </div>
        <div class="logo-text">
          <span class="logo-name">{{ branding.name }}</span>
          <span class="logo-sub">{{ branding.subtitle }}</span>
        </div>
      </div>
      <el-scrollbar class="menu-scroll">
        <el-menu
          :default-active="activeMenu"
          router
          class="menu"
          background-color="transparent"
          text-color="#94a3b8"
          active-text-color="#ffffff"
        >
          <template v-for="item in auth.menus || []" :key="item.path">
            <el-sub-menu v-if="item.children?.length" :index="item.path">
              <template #title>
                <el-icon v-if="item.icon"><component :is="item.icon" /></el-icon>
                <span>{{ item.title }}</span>
              </template>
              <el-menu-item v-for="child in item.children" :key="child.path" :index="child.path">
                {{ child.title }}
              </el-menu-item>
            </el-sub-menu>
            <el-menu-item v-else :index="item.path">
              <el-icon v-if="item.icon"><component :is="item.icon" /></el-icon>
              <span>{{ item.title }}</span>
            </el-menu-item>
          </template>
        </el-menu>
      </el-scrollbar>
    </el-aside>

    <el-container class="main-wrap">
      <el-header class="header">
        <div class="header-left">
          <h2 class="page-title">{{ pageTitle }}</h2>
          <ProjectDirBar v-if="showProjectDirBar" compact />
        </div>
        <div class="header-right">
          <el-dropdown trigger="click" @command="(cmd: string) => (cmd === 'profile' ? goProfile() : logout())">
            <div class="user-chip user-chip-clickable">
              <div class="user-avatar">{{ userInitial }}</div>
              <span class="user-name">{{ auth.user?.display_name || auth.user?.username }}</span>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile" :icon="User">个人资料</el-dropdown-item>
                <el-dropdown-item command="logout" :icon="SwitchButton">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>
      <el-main class="main">
        <router-view :key="viewKey" />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100vh;
  background: var(--op-bg);
}

.aside {
  background: var(--op-sidebar-bg);
  display: flex;
  flex-direction: column;
  border-right: 1px solid rgba(255, 255, 255, 0.06);
}

.logo {
  height: 60px;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 18px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  flex-shrink: 0;
}

.logo-mark {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: linear-gradient(135deg, #2563eb, #3b82f6);
  color: #fff;
  font-size: 13px;
  font-weight: 800;
  display: flex;
  align-items: center;
  justify-content: center;
  letter-spacing: -0.5px;
  overflow: hidden;
  flex-shrink: 0;
}

.logo-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #fff;
}

.logo-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.logo-name {
  color: #fff;
  font-size: 15px;
  font-weight: 700;
}

.logo-sub {
  color: #64748b;
  font-size: 11px;
  margin-top: 2px;
}

.menu-scroll {
  flex: 1;
}

.menu {
  border-right: none;
  padding: 8px;
}

.menu :deep(.el-menu-item),
.menu :deep(.el-sub-menu__title) {
  border-radius: 8px;
  margin-bottom: 2px;
  height: 44px;
  line-height: 44px;
}

.menu :deep(.el-menu-item.is-active) {
  background: var(--op-sidebar-active) !important;
  color: #fff !important;
  font-weight: 600;
}

.menu :deep(.el-menu-item:hover),
.menu :deep(.el-sub-menu__title:hover) {
  background: var(--op-sidebar-hover) !important;
}

.menu :deep(.el-sub-menu .el-menu-item) {
  padding-left: 48px !important;
  min-width: auto;
}

.main-wrap {
  min-width: 0;
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
}

.header {
  height: 60px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: var(--op-surface);
  border-bottom: 1px solid var(--op-border);
  box-shadow: var(--op-shadow);
}

.header-left {
  display: flex;
  align-items: center;
  gap: 20px;
  min-width: 0;
  flex: 1;
}

.page-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--op-text);
  white-space: nowrap;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 12px 4px 4px;
  background: #f8fafc;
  border-radius: 24px;
  border: 1px solid var(--op-border);
}

.user-chip-clickable {
  cursor: pointer;
}

.user-chip-clickable:hover {
  border-color: var(--el-color-primary-light-5);
}

.user-avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: linear-gradient(135deg, #2563eb, #6366f1);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
}

.user-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--op-text);
}

.main {
  padding: 20px 24px 24px;
  background: var(--op-bg);
  overflow: auto;
}
</style>
