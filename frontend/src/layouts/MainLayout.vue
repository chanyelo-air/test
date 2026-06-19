<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useProjectStore } from '@/stores/project'
import ProjectDirBar from '@/components/ProjectDirBar.vue'
import { useTheme } from '@/composables/useTheme'
import { useNotificationStore } from '@/stores/notification'
import {
  SwitchButton,
  User,
  Fold,
  MoonNight,
  Sunny,
  Bell,
  CircleCheck,
  CircleClose,
  CloseBold,
} from '@element-plus/icons-vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()
const projectStore = useProjectStore()
const { theme, toggle: toggleTheme } = useTheme()
const notification = useNotificationStore()

const SIDEBAR_WIDTH = 232
const SIDEBAR_COLLAPSED = 64
const STORAGE_KEY = 'ops-platform-sidebar-collapsed'

const isCollapsed = ref(localStorage.getItem(STORAGE_KEY) === 'true')
const sidebarWidth = computed(() => (isCollapsed.value ? SIDEBAR_COLLAPSED : SIDEBAR_WIDTH))

function toggleSidebar() {
  isCollapsed.value = !isCollapsed.value
  localStorage.setItem(STORAGE_KEY, String(isCollapsed.value))
}

onMounted(() => {
  notification.startPolling()
  branding.load()
  if (auth.isLoggedIn) {
    auth.fetchMenus()
    projectStore.fetchProjects()
  }
})

watch(
  () => auth.isLoggedIn,
  (loggedIn) => {
    if (loggedIn) {
      void projectStore.fetchProjects()
      notification.startPolling()
    } else {
      notification.stopPolling()
    }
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
    if (window.innerWidth < 1024) isCollapsed.value = true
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

function handleNotificationClick(item: { type: string; resource_type?: string; resource_id?: number }) {
  if (item.resource_type === 'pipeline_run' && item.resource_id) {
    router.push(`/projects/pipeline?id=${item.resource_id}`)
  } else if (item.resource_type === 'access_request' && item.resource_id) {
    router.push('/tickets/access-requests')
  } else if (item.type?.startsWith('pipeline_')) {
    router.push('/projects/pipeline')
  }
}

function timeAgo(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime()
  const min = Math.floor(diff / 60000)
  if (min < 1) return '刚刚'
  if (min < 60) return `${min}分钟前`
  const hr = Math.floor(min / 60)
  if (hr < 24) return `${hr}小时前`
  const day = Math.floor(hr / 24)
  if (day < 30) return `${day}天前`
  return dateStr.slice(0, 10)
}

</script>

<template>
  <el-container class="layout">
    <el-aside :width="`${sidebarWidth}px`" class="aside" :class="{ collapsed: isCollapsed }">
      <div class="logo">
        <div class="logo-mark">
          <img v-if="branding.safeLogoUrl" :src="branding.safeLogoUrl" alt="" class="logo-img" />
          <span v-else>{{ branding.logo_abbr }}</span>
        </div>
        <Transition name="fade">
          <div v-if="!isCollapsed" class="logo-text">
            <span class="logo-name">{{ branding.name }}</span>
            <span class="logo-sub">{{ branding.subtitle }}</span>
          </div>
        </Transition>
      </div>
      <el-scrollbar class="menu-scroll">
        <el-menu
          :default-active="activeMenu"
          :collapse="isCollapsed"
          :collapse-transition="false"
          router
          class="menu"
          background-color="transparent"
          text-color="var(--op-text-muted)"
          active-text-color="#ffffff"
          popper-effect="dark"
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

      <div class="sidebar-footer">
        <el-tooltip :content="isCollapsed ? '展开侧栏' : '收起侧栏'" placement="right" :show-after="300">
          <button class="collapse-btn" @click="toggleSidebar">
            <el-icon class="collapse-icon" :class="{ rotated: isCollapsed }">
              <Fold />
            </el-icon>
          </button>
        </el-tooltip>
      </div>
    </el-aside>

    <el-container class="main-wrap">
      <el-header class="header">
        <div class="header-left">
          <Transition name="fade" mode="out-in">
            <h2 :key="pageTitle" class="page-title">{{ pageTitle }}</h2>
          </Transition>
          <ProjectDirBar v-if="showProjectDirBar" compact />
        </div>
        <div class="header-right">
          <el-tooltip :content="theme === 'light' ? '夜间模式' : '日间模式'" placement="bottom">
            <button class="theme-btn" @click="toggleTheme">
              <el-icon><Sunny v-if="theme === 'dark'" /><MoonNight v-else /></el-icon>
            </button>
          </el-tooltip>

          <!-- 通知中心 -->
          <el-popover
            placement="bottom-end"
            :width="360"
            trigger="click"
            @show="notification.openDropdown()"
            @hide="notification.closeDropdown()"
          >
            <template #reference>
              <button class="bell-btn">
                <el-badge :value="notification.unreadCount" :hidden="notification.unreadCount === 0" :max="99">
                  <el-icon :size="20"><Bell /></el-icon>
                </el-badge>
              </button>
            </template>
            <div class="notification-panel">
              <div class="notification-header">
                <span class="notification-title">通知</span>
                <el-button
                  v-if="notification.unreadCount > 0"
                  link
                  type="primary"
                  size="small"
                  @click="notification.markAllAsRead()"
                >
                  全部标为已读
                </el-button>
              </div>
              <el-divider style="margin: 8px 0" />
              <div v-if="notification.recentNotifications.length === 0" class="notification-empty">
                暂无通知
              </div>
              <div v-else class="notification-list">
                <div
                  v-for="item in notification.recentNotifications"
                  :key="item.id"
                  class="notification-item"
                  :class="{ unread: !item.is_read }"
                  @click="
                    notification.markAsRead(item.id);
                    handleNotificationClick(item);
                  "
                >
                  <div class="notification-item-icon">
                    <el-icon v-if="item.type === 'pipeline_success'" color="#67c23a"><CircleCheck /></el-icon>
                    <el-icon v-else-if="item.type === 'pipeline_failed'" color="#f56c6c"><CircleClose /></el-icon>
                    <el-icon v-else-if="item.type === 'ticket_approved'" color="#409eff"><CircleCheck /></el-icon>
                    <el-icon v-else-if="item.type === 'ticket_rejected'" color="#e6a23c"><CloseBold /></el-icon>
                    <el-icon v-else-if="item.type === 'ticket_pending_approval'" color="#909399"><Bell /></el-icon>
                    <el-icon v-else color="#909399"><Bell /></el-icon>
                  </div>
                  <div class="notification-item-body">
                    <div class="notification-item-title">{{ item.title }}</div>
                    <div v-if="item.content" class="notification-item-content">{{ item.content }}</div>
                    <div class="notification-item-time">{{ timeAgo(item.created_at) }}</div>
                  </div>
                </div>
              </div>
            </div>
          </el-popover>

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
        <div class="main-inner">
          <router-view :key="viewKey" />
        </div>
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
  transition: width 0.25s ease;
  overflow: hidden;
}

.logo {
  height: 64px;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 0 16px;
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  flex-shrink: 0;
  overflow: hidden;
  white-space: nowrap;
}

.collapsed .logo {
  justify-content: center;
  padding: 0;
}

.logo-mark {
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: var(--op-primary);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  flex-shrink: 0;
}

.logo-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #fff;
  border-radius: 8px;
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
  letter-spacing: -0.02em;
}

.logo-sub {
  color: #94a3b8;
  font-size: 11px;
  margin-top: 2px;
}

.menu-scroll {
  flex: 1;
  position: relative;
  z-index: 1;
}

.menu {
  border-right: none;
  padding: 8px;
}

.collapsed .menu {
  padding: 8px 6px;
}

.menu :deep(.el-menu-item),
.menu :deep(.el-sub-menu__title) {
  border-radius: 10px;
  margin-bottom: 2px;
  height: 44px;
  line-height: 44px;
  font-weight: 500;
  transition: background 0.3s cubic-bezier(0.32, 0.72, 0, 1);
}

.menu :deep(.el-menu-item.is-active) {
  background: var(--op-sidebar-active) !important;
  color: #ffffff !important;
  font-weight: 600;
  box-shadow: inset 3px 0 0 var(--op-primary-light);
}

.menu :deep(.el-menu-item:hover),
.menu :deep(.el-sub-menu__title:hover) {
  background: var(--op-sidebar-hover) !important;
}

.menu :deep(.el-sub-menu .el-menu-item) {
  padding-left: 48px !important;
  min-width: auto;
}

.sidebar-footer {
  flex-shrink: 0;
  display: flex;
  justify-content: center;
  padding: 8px 0;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.collapse-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: none;
  background: transparent;
  color: var(--op-text-muted);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  transition: background 0.15s ease, color 0.15s ease, transform 0.2s ease;
}

.collapse-btn:hover {
  background: var(--op-sidebar-hover);
  color: var(--op-text);
}

.collapse-icon {
  transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1);
}

.collapse-icon.rotated {
  transform: rotate(180deg);
}

.main-wrap {
  min-width: 0;
  min-height: 0;
  flex: 1;
  display: flex;
  flex-direction: column;
}

.header {
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
  background: var(--op-surface-solid);
  border-bottom: 1px solid var(--op-border);
  position: relative;
  z-index: 2;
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
  font-size: 16px;
  font-weight: 600;
  color: var(--op-text);
  white-space: nowrap;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.theme-btn {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  border: 1px solid var(--op-border);
  background: var(--op-surface-muted);
  color: var(--op-text-secondary);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  transition: all 0.3s cubic-bezier(0.32, 0.72, 0, 1);
}

.theme-btn:hover {
  background: var(--op-surface);
  border-color: var(--op-primary-light);
  color: var(--op-primary);
  box-shadow: var(--op-shadow-soft);
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 12px 4px 4px;
  background: var(--op-surface-muted);
  border-radius: 999px;
  border: 1px solid var(--op-border);
}

.user-chip-clickable {
  cursor: pointer;
  transition: border-color 0.3s cubic-bezier(0.32, 0.72, 0, 1), box-shadow 0.3s cubic-bezier(0.32, 0.72, 0, 1);
}

.user-chip-clickable:hover {
  border-color: var(--op-primary-light);
  box-shadow: var(--op-shadow-soft);
}

.user-avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--op-primary);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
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
  position: relative;
  padding: var(--op-layout-padding, 24px);
  background: transparent;
  overflow: auto;
}

.main-inner {
  position: relative;
  z-index: 1;
  min-height: 100%;
}

/* Fix collapsed sub-menu popup styling */
.aside :deep(.el-popper) {
  background: var(--op-sidebar-bg) !important;
  border: 1px solid rgba(255, 255, 255, 0.08) !important;
  border-radius: 8px !important;
  padding: 4px !important;
}

.aside :deep(.el-menu--popup .el-menu-item) {
  background: transparent !important;
  color: var(--op-text-muted) !important;
  border-radius: 6px;
  margin: 2px 4px;
  height: 40px;
  line-height: 40px;
}

.aside :deep(.el-menu--popup .el-menu-item:hover) {
  background: var(--op-sidebar-hover) !important;
  color: var(--op-text) !important;
}

/* 通知中心 */
.bell-btn {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  border: 1px solid var(--op-border);
  background: var(--op-surface-muted);
  color: var(--op-text-secondary);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  transition: all 0.3s cubic-bezier(0.32, 0.72, 0, 1);
}

.bell-btn:hover {
  background: var(--op-surface);
  border-color: var(--op-primary-light);
  color: var(--op-primary);
  box-shadow: var(--op-shadow-soft);
}
.notification-panel {
  font-size: 13px;
}
.notification-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 0;
}
.notification-title {
  font-weight: 600;
  color: var(--op-text);
}
.notification-empty {
  text-align: center;
  color: var(--op-text-muted);
  padding: 24px 0;
}
.notification-list {
  max-height: 320px;
  overflow-y: auto;
}
.notification-item {
  display: flex;
  gap: 10px;
  padding: 10px 8px;
  border-radius: 8px;
  cursor: pointer;
  transition: background 0.12s ease;
}
.notification-item:hover {
  background: var(--el-fill-color-light);
}
.notification-item.unread {
  background: var(--el-color-primary-light-9);
}
.notification-item.unread:hover {
  background: var(--el-color-primary-light-8);
}
.notification-item-icon {
  flex-shrink: 0;
  width: 28px;
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  margin-top: 2px;
}
.notification-item-body {
  flex: 1;
  min-width: 0;
}
.notification-item-title {
  font-weight: 500;
  color: var(--op-text);
  line-height: 1.3;
}
.notification-item-content {
  color: var(--op-text-muted);
  font-size: 12px;
  margin-top: 2px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.notification-item-time {
  color: var(--op-text-placeholder);
  font-size: 11px;
  margin-top: 4px;
}
</style>
