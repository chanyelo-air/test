import { defineStore } from 'pinia'
import { authApi, type MenuItem, type UserInfo } from '@/api'
import { useProjectStore } from '@/stores/project'

/** 仅作分组、不可直接访问的父级菜单 */
const GROUP_MENU_PATHS = new Set([
  '/cmdb',
  '/secrets',
  '/projects',
  '/ops',
  '/security',
  '/database',
  '/tickets',
  '/system',
])

function normalizeMenus(items: MenuItem[]): MenuItem[] {
  return items.filter((item) => {
    if (GROUP_MENU_PATHS.has(item.path)) {
      return (item.children?.length ?? 0) > 0
    }
    return true
  })
}

export const useAuthStore = defineStore('auth', {
  state: () => ({
    user: null as UserInfo | null,
    menus: [] as MenuItem[],
    menusLoaded: false,
    sessionChecked: false,
  }),
  getters: {
    isLoggedIn: (state) => !!state.user,
    hasPermission: (state) => (code: string) => {
      if (!state.user) return false
      if (state.user.is_superuser || state.user.permissions.includes('*')) return true
      return state.user.permissions.includes(code)
    },
    allowedMenuPaths: (state): string[] => {
      const paths: string[] = []
      for (const item of state.menus) {
        paths.push(item.path)  // 包含组路径，用于前缀匹配子页面
        if (item.children?.length) {
          for (const child of item.children) paths.push(child.path)
        }
      }
      return paths
    },
  },
  actions: {
    async login(
      username: string,
      password: string,
      authType: 'local' | 'ldap',
      captcha?: { captcha_id: string; captcha_code: string },
    ) {
      await authApi.login({
        username,
        password,
        auth_type: authType,
        captcha_id: captcha?.captcha_id,
        captcha_code: captcha?.captcha_code,
      })
      await this.fetchProfile()
      this.sessionChecked = true
      await this.fetchMenus()
      await useProjectStore().fetchProjects()
    },
    async restoreSession() {
      if (this.sessionChecked && this.user) return true
      try {
        await this.fetchProfile()
        this.sessionChecked = true
        return true
      } catch {
        this.user = null
        this.sessionChecked = true
        return false
      }
    },
    async fetchProfile() {
      const { data } = await authApi.me()
      this.user = data
    },
    async fetchMenus() {
      try {
        const { data } = await authApi.menus()
        this.menus = normalizeMenus(Array.isArray(data) ? data : [])
        this.menusLoaded = true
      } catch {
        this.menus = []
        this.menusLoaded = false
      }
    },
    async logout() {
      try {
        await authApi.logout()
      } catch {
        /* 会话已失效时仍清理本地状态 */
      }
      this.user = null
      this.menus = []
      this.menusLoaded = false
      this.sessionChecked = false
      localStorage.removeItem('token')
    },
  },
})
