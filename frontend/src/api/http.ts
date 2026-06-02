import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios'
import { CSRF_HEADER, isUnsafeMethod, readCsrfCookie } from '@/utils/csrf'

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 15000,
  withCredentials: true,
})

let csrfRefreshPromise: Promise<void> | null = null

async function refreshCsrfToken(): Promise<void> {
  if (!csrfRefreshPromise) {
    csrfRefreshPromise = api
      .get<{ csrf_token: string }>('/auth/csrf')
      .then(() => undefined)
      .finally(() => {
        csrfRefreshPromise = null
      })
  }
  await csrfRefreshPromise
}

function attachCsrfHeader(config: InternalAxiosRequestConfig) {
  if (!isUnsafeMethod(config.method)) return
  const csrf = readCsrfCookie()
  if (csrf) {
    config.headers.set(CSRF_HEADER, csrf)
  }
}

api.interceptors.request.use((config) => {
  const projectId = localStorage.getItem('currentProjectId')
  if (projectId) {
    config.headers.set('X-Project-Id', projectId)
  }
  attachCsrfHeader(config)
  return config
})

api.interceptors.response.use(
  (res) => res,
  async (error: AxiosError<{ detail?: string }>) => {
    if (error.code === 'ECONNABORTED') {
      error.message = '请求超时，请确认后端服务已启动'
    }

    const original = error.config as InternalAxiosRequestConfig & { _csrfRetried?: boolean }
    const detail = error.response?.data?.detail || ''
    if (
      error.response?.status === 403 &&
      typeof detail === 'string' &&
      detail.includes('CSRF') &&
      original &&
      !original._csrfRetried &&
      isUnsafeMethod(original.method)
    ) {
      original._csrfRetried = true
      await refreshCsrfToken()
      attachCsrfHeader(original)
      return api.request(original)
    }

    if (error.response?.status === 401) {
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login'
      }
    }
    return Promise.reject(error)
  },
)

export default api
