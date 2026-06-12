import axios, { type AxiosError, type InternalAxiosRequestConfig } from 'axios'
import { handleUnauthorized } from '@/utils/authSession'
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

function setHeader(config: InternalAxiosRequestConfig, name: string, value: string) {
  const headers = config.headers
  if (headers && typeof (headers as { set?: (k: string, v: string) => void }).set === 'function') {
    ;(headers as { set: (k: string, v: string) => void }).set(name, value)
  } else {
    config.headers = { ...(headers as Record<string, string>), [name]: value }
  }
}

function attachCsrfHeader(config: InternalAxiosRequestConfig) {
  if (!isUnsafeMethod(config.method)) return
  const csrf = readCsrfCookie()
  if (csrf) {
    setHeader(config, CSRF_HEADER, csrf)
  }
}

api.interceptors.request.use(async (config) => {
  const projectId = localStorage.getItem('currentProjectId')
  if (projectId) {
    setHeader(config, 'X-Project-Id', projectId)
  }
  if (isUnsafeMethod(config.method) && !readCsrfCookie() && !config.url?.includes('/auth/csrf')) {
    await refreshCsrfToken()
  }
  attachCsrfHeader(config)
  return config
})

api.interceptors.response.use(
  (res) => res,
  async (error: AxiosError<{ detail?: string }>) => {
    if (error.code === 'ECONNABORTED') {
      error.message = '请求超时，请稍后重试'
    } else if (!error.response) {
      error.message = '网络异常，请检查连接后重试'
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
      void handleUnauthorized()
    }
    return Promise.reject(error)
  },
)

export default api
