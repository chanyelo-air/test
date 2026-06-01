import axios from 'axios'

const api = axios.create({
  baseURL: '/api/v1',
  timeout: 15000,
  withCredentials: true,
})

api.interceptors.request.use((config) => {
  const projectId = localStorage.getItem('currentProjectId')
  if (projectId) {
    config.headers['X-Project-Id'] = projectId
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  (error) => {
    if (error.code === 'ECONNABORTED') {
      error.message = '请求超时，请确认后端服务已启动'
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
