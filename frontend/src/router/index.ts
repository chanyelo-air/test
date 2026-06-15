import { createRouter, createWebHistory } from 'vue-router'

import { authApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { ensureCsrfToken } from '@/utils/csrf'

import { useProjectStore } from '@/stores/project'

import { openTerminalWindow } from '@/utils/openTerminalWindow'



const router = createRouter({

  history: createWebHistory(),

  routes: [

    {

      path: '/login',

      name: 'login',

      component: () => import('@/views/LoginView.vue'),

      meta: { public: true },

    },

    {

      path: '/terminal',

      name: 'terminal',

      component: () => import('@/views/ops/TerminalWorkspace.vue'),

      meta: { standalone: true },

    },

    {

      path: '/',

      component: () => import('@/layouts/MainLayout.vue'),

      redirect: '/dashboard',

      children: [

        { path: 'dashboard', name: 'dashboard', component: () => import('@/views/DashboardView.vue') },

        { path: 'profile', name: 'profile', component: () => import('@/views/ProfileView.vue'), meta: { selfService: true } },

        { path: 'cmdb/tree', name: 'cmdb-tree', component: () => import('@/views/cmdb/CmdbTreeView.vue') },

        { path: 'cmdb/credentials', name: 'cmdb-credentials', component: () => import('@/views/cmdb/CredentialsView.vue') },

        { path: 'cmdb/registries', name: 'cmdb-registries', component: () => import('@/views/projects/RegistriesView.vue') },

        { path: 'projects/registries', redirect: '/cmdb/registries' },

        { path: 'system/projects', redirect: { path: '/system/settings', query: { tab: 'projects' } } },

        { path: 'projects/apps', name: 'projects-apps', component: () => import('@/views/projects/AppListView.vue') },

        { path: 'projects/envs', name: 'projects-envs', component: () => import('@/views/projects/AppEnvView.vue') },

        { path: 'projects/list', redirect: '/projects/apps' },

        { path: 'projects/pipeline', name: 'projects-pipeline', component: () => import('@/views/projects/PipelineView.vue') },

        { path: 'system/users', name: 'system-users', component: () => import('@/views/system/UsersView.vue') },

        { path: 'system/roles', name: 'system-roles', component: () => import('@/views/system/RolesView.vue') },

        { path: 'system/settings', name: 'system-settings', component: () => import('@/views/system/SettingsView.vue') },

        { path: 'system/job-marketplace', name: 'system-job-marketplace', component: () => import('@/views/system/JobMarketplaceView.vue') },

        { path: 'system/asset-grants', name: 'system-asset-grants', component: () => import('@/views/system/AssetGrantsView.vue') },

        { path: 'tickets/access-requests', name: 'tickets-access-requests', component: () => import('@/views/tickets/AccessRequestsView.vue') },
        { path: 'system/access-requests', redirect: '/tickets/access-requests' },

        { path: 'system/audit-logs', name: 'system-audit-logs', component: () => import('@/views/system/AuditLogsView.vue') },

        { path: 'ops/jobs', name: 'ops-jobs', component: () => import('@/views/ops/JobsView.vue') },

        { path: 'ops/job-schedules', name: 'ops-job-schedules', component: () => import('@/views/ops/JobSchedulesView.vue') },

        { path: 'security/sessions', name: 'security-sessions', component: () => import('@/views/security/SessionRecordingsView.vue') },

        { path: 'security/dangerous-rules', name: 'security-dangerous-rules', component: () => import('@/views/security/DangerousRulesView.vue') },


        { path: 'ops/terminal', redirect: '/terminal' },

      ],

    },

  ],

})



const REDIRECT_ONLY_PATHS = new Set([
  '/projects/registries',
  '/projects/list',
  '/system/projects',
  '/system/access-requests',
  '/ops/terminal',
])

const SELF_SERVICE_PATHS = new Set(['/profile'])

const CHUNK_RELOAD_KEY = 'ops:chunk-reload'

const isChunkLoadError = (message: string) =>
  /Failed to fetch dynamically imported module|Importing a module script failed|Loading chunk [\d]+ failed/i.test(
    message,
  )

router.onError((error, to) => {
  if (!isChunkLoadError(error.message)) return
  const target = to.fullPath
  if (sessionStorage.getItem(CHUNK_RELOAD_KEY) === target) {
    sessionStorage.removeItem(CHUNK_RELOAD_KEY)
    console.error('[router] chunk load failed after reload:', error)
    return
  }
  sessionStorage.setItem(CHUNK_RELOAD_KEY, target)
  window.location.assign(target)
})

router.beforeEach(async (to, from) => {
  const auth = useAuthStore()
  if (to.meta.public) {
    if (to.path === '/login') {
      await ensureCsrfToken(() => authApi.fetchCsrf())
    }
    return true
  }

  await ensureCsrfToken(() => authApi.fetchCsrf())

  const sessionOk = await auth.restoreSession()
  if (!sessionOk) return '/login'

  // 主应用内点击 Web 终端菜单 → 新开浏览器窗口，不占用当前页
  if (to.path === '/terminal' && from.name && from.path !== '/terminal' && from.path !== '/login') {
    const tabRaw = to.query.tab
    const tab = (Array.isArray(tabRaw) ? tabRaw[0] : tabRaw) === 'sftp' ? 'sftp' : undefined
    openTerminalWindow({ tab })
    return false
  }

  if (!to.meta.standalone) {
    if (!auth.menusLoaded) {
      await auth.fetchMenus()
    }

    if (!REDIRECT_ONLY_PATHS.has(to.path) && !SELF_SERVICE_PATHS.has(to.path)) {
      if (!auth.menusLoaded) {
        return '/login'
      }
      const allowed = auth.allowedMenuPaths
      if (!allowed.includes(to.path)) {
        return allowed.length ? allowed[0] : '/login'
      }
    }

    const projectStore = useProjectStore()
    if (!projectStore.projects.length) {
      await projectStore.fetchProjects()
    }
  }
  return true
})



export default router

