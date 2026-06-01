import { defineStore } from 'pinia'
import { projectApi } from '@/api'

export interface Project {
  id: number
  name: string
  code: string
  description?: string
  is_active?: boolean
}

export const useProjectStore = defineStore('project', {
  state: () => ({
    projects: [] as Project[],
    currentProjectId: Number(localStorage.getItem('currentProjectId') || 0) || null as number | null,
  }),
  getters: {
    currentProject(state): Project | undefined {
      return state.projects.find((p) => p.id === state.currentProjectId)
    },
  },
  actions: {
    async fetchProjects() {
      const { data } = await projectApi.list()
      this.projects = data.filter((p) => p.is_active !== false)
      const stillValid = this.currentProjectId && this.projects.some((p) => p.id === this.currentProjectId)
      if (!stillValid) {
        if (this.projects.length) {
          this.setCurrentProject(this.projects[0].id)
        } else {
          this.currentProjectId = null
          localStorage.removeItem('currentProjectId')
        }
      }
    },
    setCurrentProject(id: number) {
      this.currentProjectId = id
      localStorage.setItem('currentProjectId', String(id))
    },
  },
})
