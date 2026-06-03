import api from './http'

export interface SecretCopyItem {
  project_id: number
  project_name: string
  id: number
  name: string
}

export interface SecretCopyResult {
  items: SecretCopyItem[]
}

export interface LoginPayload {
  username: string
  password: string
  auth_type: 'local' | 'ldap'
}

export interface MenuItem {
  path: string
  title: string
  icon?: string
  permission?: string
  children?: MenuItem[]
}

export interface UserInfo {
  id: number
  username: string
  display_name?: string
  email?: string
  is_superuser: boolean
  permissions: string[]
  roles: Array<{ id: number; name: string }>
}

export interface EditionInfo {
  edition: string
  label: string
  features: Record<string, boolean>
}

export interface AppEnv {
  id: number
  app_id: number
  env_name: string
  deploy_type?: 'docker' | 'git'
  registry_id?: number | null
  registry_name?: string | null
  image_repo?: string
  git_repo_url?: string | null
  git_credential_id?: number | null
  git_credential_name?: string | null
  git_workdir?: string | null
  git_ref_mode?: 'tag' | 'branch' | 'both'
  git_ref_filter?: string | null
  image_tag_filter?: string | null
  build_language?: string | null
  build_language_version?: string | null
  auto_install_runtime?: boolean
  build_script?: string | null
  build_container_image?: string | null
  publish_target?: 'local' | 'remote'
  publish_mode?: 'auto' | 'binary' | 'docker'
  approval_required?: boolean
  binary_artifact_path?: string | null
  deploy_script?: string | null
  container_port?: number
  health_check_url?: string
  port_mappings?: string
  network_mode?: string
  container_args?: string
  host_ids: number[]
  node_ids?: number[]
  host_names?: string[]
  node_names?: string[]
  resolved_host_count?: number
}

export interface AppWithEnvs {
  id: number
  project_id: number
  name: string
  description?: string
  created_at: string
  envs: AppEnv[]
}

export interface PipelineRun {
  id: number
  project_id: number
  app_id: number
  app_env_id: number
  image_tag: string
  deploy_type?: 'docker' | 'git'
  git_ref_type?: 'tag' | 'branch' | null
  build_number?: number | null
  build_id?: string | null
  publish_target?: 'local' | 'remote' | null
  artifact_type?: 'binary' | 'docker' | null
  status: string
  current_step?: string
  created_at: string
  finished_at?: string
  logs?: string
  app_name?: string
  env_name?: string
  image_repo?: string
  git_repo_url?: string | null
  triggered_by_username?: string
  approved_by_username?: string | null
  approved_at?: string | null
  approval_comment?: string | null
  elapsed_seconds?: number
}

export const authApi = {
  fetchCsrf: () => api.get<{ csrf_token: string }>('/auth/csrf'),
  login: (data: LoginPayload) => api.post('/auth/login', data),
  logout: () => api.post('/auth/logout'),
  me: () => api.get<UserInfo>('/auth/me'),
  menus: () => api.get<MenuItem[]>('/auth/menus'),
  edition: () => api.get<EditionInfo>('/auth/edition'),
}

export interface DashboardStats {
  project_count: number
  host_count: number
  app_count: number
  credential_count: number
  pipeline_running: number
  pipeline_failed_7d: number
  pipeline_success_7d: number
  job_failed_7d: number
  job_success_7d: number
  recent_pipeline_runs: Array<{
    id: number
    project_id: number
    app_name?: string
    env_name?: string
    image_tag: string
    status: string
    created_at: string
  }>
  recent_job_runs: Array<{
    id: number
    name: string
    status: string
    host_count: number
    created_at: string
  }>
}

export const dashboardApi = {
  stats: () => api.get<DashboardStats>('/dashboard/stats'),
}

export const projectApi = {
  list: () => api.get('/projects'),
  create: (data: object) => api.post('/projects', data),
  update: (projectId: number, data: object) => api.put(`/projects/${projectId}`, data),
  delete: (projectId: number) => api.delete(`/projects/${projectId}`),
  apps: (projectId: number) => api.get(`/projects/${projectId}/apps`),
  appsWithEnvs: (projectId: number) => api.get<AppWithEnvs[]>(`/projects/${projectId}/apps-with-envs`),
  createApp: (projectId: number, data: object) => api.post(`/projects/${projectId}/apps`, data),
  updateApp: (projectId: number, appId: number, data: object) =>
    api.put(`/projects/${projectId}/apps/${appId}`, data),
  deleteApp: (projectId: number, appId: number) => api.delete(`/projects/${projectId}/apps/${appId}`),
  copyApp: (projectId: number, appId: number, data: { target_project_ids: number[] }) =>
    api.post<{ items: Array<{ project_id: number; project_name: string; app_id: number; app_name: string }> }>(
      `/projects/${projectId}/apps/${appId}/copy`,
      data,
    ),
  createEnv: (projectId: number, appId: number, data: object) =>
    api.post(`/projects/${projectId}/apps/${appId}/envs`, data),
  updateEnv: (projectId: number, appId: number, envId: number, data: object) =>
    api.put(`/projects/${projectId}/apps/${appId}/envs/${envId}`, data),
  deleteEnv: (projectId: number, appId: number, envId: number) =>
    api.delete<{ message: string }>(`/projects/${projectId}/apps/${appId}/envs/${envId}`),
}

export const cmdbApi = {
  tree: () => api.get('/cmdb/nodes/tree'),
  allHosts: () => api.get('/cmdb/hosts'),
  createNode: (data: object) => api.post('/cmdb/nodes', data),
  updateNode: (nodeId: number, data: object) => api.put(`/cmdb/nodes/${nodeId}`, data),
  deleteNode: (nodeId: number) => api.delete(`/cmdb/nodes/${nodeId}`),
  hosts: (nodeId: number) => api.get(`/cmdb/nodes/${nodeId}/hosts`),
  createHost: (data: object) => api.post('/cmdb/hosts', data),
  updateHost: (hostId: number, data: object) => api.put(`/cmdb/hosts/${hostId}`, data),
  moveHosts: (data: { host_ids: number[]; target_node_id: number }) =>
    api.post('/cmdb/hosts/move', data),
  deleteHost: (hostId: number) => api.delete(`/cmdb/hosts/${hostId}`),
  credentials: () => api.get('/cmdb/credentials'),
  createCredential: (data: object) => api.post('/cmdb/credentials', data),
  updateCredential: (credId: number, data: object) => api.put(`/cmdb/credentials/${credId}`, data),
  validateCredential: (data: object) => api.post('/cmdb/credentials/validate', data),
  deleteCredential: (credId: number) => api.delete(`/cmdb/credentials/${credId}`),
  copyCredential: (credId: number, data: { target_project_ids: number[] }) =>
    api.post<SecretCopyResult>(`/cmdb/credentials/${credId}/copy`, data),
  cloudRegions: () => api.get<{ aliyun: string[]; tencent: string[] }>('/cmdb/cloud/regions'),
  syncAliyun: (data: { credential_id: number; region: string; node_id: number }) =>
    api.post<CmdbSyncResult>('/cmdb/sync/aliyun', data),
  syncTencent: (data: { credential_id: number; region: string; node_id: number }) =>
    api.post<CmdbSyncResult>('/cmdb/sync/tencent', data),
  cloudSyncRules: () => api.get<CloudSyncRule[]>('/cmdb/cloud-sync-rules'),
  createCloudSyncRule: (data: CloudSyncRulePayload) =>
    api.post<CloudSyncRule>('/cmdb/cloud-sync-rules', data),
  updateCloudSyncRule: (id: number, data: Partial<CloudSyncRulePayload>) =>
    api.put<CloudSyncRule>(`/cmdb/cloud-sync-rules/${id}`, data),
  deleteCloudSyncRule: (id: number) => api.delete<{ message: string }>(`/cmdb/cloud-sync-rules/${id}`),
  runCloudSyncRule: (id: number) => api.post<CmdbSyncResult>(`/cmdb/cloud-sync-rules/${id}/run`),
  importHosts: (nodeId: number, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post<CmdbImportResult>(`/cmdb/hosts/import?node_id=${nodeId}`, form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  downloadImportTemplate: async () => {
    const res = await api.get('/cmdb/hosts/import-template', { responseType: 'blob' })
    return res.data as Blob
  },
  assetGrants: () => api.get<AssetGrant[]>('/cmdb/asset-grants'),
  assetGrantProjects: () => api.get<AssetGrantProject[]>('/cmdb/asset-grants/projects'),
  assetGrantActions: () => api.get<Record<string, AssetGrantAction[]>>('/cmdb/asset-grants/actions'),
  assetGrantResources: (projectId: number) =>
    api.get<AssetGrantResources>(`/cmdb/asset-grants/resources?project_id=${projectId}`),
  createAssetGrant: (data: object) => api.post<AssetGrant>('/cmdb/asset-grants', data),
  createAssetGrantsBatch: (data: object) => api.post<AssetGrant[]>('/cmdb/asset-grants/batch', data),
  deleteAssetGrant: (id: number) => api.delete<{ message: string }>(`/cmdb/asset-grants/${id}`),
}

export interface CmdbSyncResult {
  created: number
  updated: number
  total_fetched: number
  errors: string[]
}

export interface CloudSyncRule {
  id: number
  project_id: number
  name: string
  provider: 'aliyun' | 'tencent'
  credential_id: number
  credential_name?: string
  region: string
  node_id: number
  node_name?: string
  sync_mode: 'manual' | 'auto'
  is_enabled: boolean
  last_sync_at?: string
  last_sync_status?: string
  last_sync_message?: string
  created_at: string
  updated_at: string
}

export interface CloudSyncRulePayload {
  name: string
  provider: 'aliyun' | 'tencent'
  credential_id: number
  region: string
  node_id: number
  sync_mode: 'manual' | 'auto'
  is_enabled?: boolean
}

export interface CmdbImportResult {
  created: number
  updated: number
  skipped: number
  errors: string[]
}

export interface RbacUser {
  id: number
  username: string
  display_name?: string
  email?: string
  auth_source: string
  is_active: boolean
  is_superuser: boolean
  roles: Array<{ id: number; name: string; permissions?: Array<{ id: number; code: string }> }>
  permissions: string[]
  created_at: string
}

export interface RbacRole {
  id: number
  name: string
  description?: string
  permissions: Array<{ id: number; code: string; name: string; module: string }>
}

export interface RbacPermission {
  id: number
  code: string
  name: string
  module: string
}

export interface AssetGrant {
  id: number
  grantee_type: string
  grantee_id: number
  target_type: string
  target_project_id: number | null
  target_node_id: number | null
  target_host_id: number | null
  target_app_id: number | null
  target_job_id: number | null
  allow_actions: string[]
  target_label?: string
  project_id?: number | null
  project_name?: string | null
}

export interface AssetGrantProject {
  id: number
  name: string
  code: string
}

export interface AssetGrantAction {
  value: string
  label: string
  desc: string
}

export interface AssetGrantResources {
  project: { id: number; name: string }
  hosts: Array<{ id: number; name: string; hostname: string; ip: string; node_id: number }>
  apps: Array<{ id: number; name: string; env_names: string[] }>
  jobs: Array<{ id: number; name: string; script_preview: string }>
}

export interface CmdbNodeTree {
  id: number
  name: string
  children?: CmdbNodeTree[]
}

export interface CmdbHostBrief {
  id: number
  name: string
  hostname: string
  node_id?: number
  node_name?: string
}

export const rbacApi = {
  users: () => api.get<RbacUser[]>('/rbac/users'),
  createUser: (data: object) => api.post<RbacUser>('/rbac/users', data),
  updateUser: (id: number, data: object) => api.put<RbacUser>(`/rbac/users/${id}`, data),
  deleteUser: (id: number) => api.delete<{ message: string }>(`/rbac/users/${id}`),
  roles: () => api.get<RbacRole[]>('/rbac/roles'),
  createRole: (data: object) => api.post<RbacRole>('/rbac/roles', data),
  updateRole: (id: number, data: object) => api.put<RbacRole>(`/rbac/roles/${id}`, data),
  permissions: () => api.get<RbacPermission[]>('/rbac/permissions'),
}

export interface AuditLog {
  id: number
  user_id?: number
  username?: string
  action: string
  resource_type?: string
  resource_id?: string
  host_id?: number
  host_name?: string
  detail?: Record<string, unknown>
  ip_address?: string
  created_at: string
}

export const registryApi = {
  list: () => api.get<ImageRegistry[]>('/registries'),
  create: (data: object) => api.post<ImageRegistry>('/registries', data),
  update: (id: number, data: object) => api.put<ImageRegistry>(`/registries/${id}`, data),
  delete: (id: number) => api.delete(`/registries/${id}`),
  test: (id: number) => api.post<{ message: string }>(`/registries/${id}/test`),
  copy: (id: number, data: { target_project_ids: number[] }) =>
    api.post<SecretCopyResult>(`/registries/${id}/copy`, data),
  searchRepos: (q: string, registryId?: number) =>
    api.get<{ keyword: string; repositories: RegistryRepoItem[] }>('/registries/search/repos', {
      params: { q, registry_id: registryId },
    }),
  listTags: (registryId: number, imageRepo: string) =>
    api.get<{ tags: string[] }>(`/registries/${registryId}/tags`, {
      params: { image_repo: imageRepo },
    }),
}

export interface ImageRegistry {
  id: number
  name: string
  provider: 'harbor' | 'aliyun' | 'tencent'
  registry_url: string
  namespace?: string
  username?: string
  verify_ssl: boolean
  is_active: boolean
  description?: string
  created_at: string
}

export interface RegistryRepoItem {
  registry_id: number
  registry_name: string
  provider: string
  image_repo: string
  registry_url: string
}

export const auditApi = {
  logs: (params?: object) => api.get<{ items: AuditLog[]; total: number }>('/audit/logs', { params }),
}

export interface DangerousRule {
  id: number
  name: string
  pattern: string
  description?: string
  enabled: boolean
  apply_webssh: boolean
  apply_job: boolean
  is_builtin: boolean
  created_at: string
  updated_at: string
}

export interface TerminalSessionRecord {
  id: number
  user_id: number
  username?: string
  host_id: number
  host_name?: string
  ip_address?: string
  status: string
  started_at: string
  ended_at?: string
  recording_format?: string
  transcript_size: number
  transcript?: string
}

export const securityApi = {
  sessions: (params?: object) =>
    api.get<{ items: TerminalSessionRecord[]; total: number }>('/security/sessions', { params }),
  getSession: (id: number) => api.get<TerminalSessionRecord>(`/security/sessions/${id}`),
  dangerousRules: () => api.get<DangerousRule[]>('/security/dangerous-rules'),
  createRule: (data: object) => api.post<DangerousRule>('/security/dangerous-rules', data),
  updateRule: (id: number, data: object) => api.put<DangerousRule>(`/security/dangerous-rules/${id}`, data),
  deleteRule: (id: number) => api.delete(`/security/dangerous-rules/${id}`),
}

export const pipelineApi = {
  runs: (projectId: number) => api.get<PipelineRun[]>('/pipeline/runs', { params: { project_id: projectId } }),
  getRun: (projectId: number, runId: number) =>
    api.get<PipelineRun>(`/pipeline/runs/${runId}`, {
      params: { project_id: projectId },
      timeout: 60000,
    }),
  harborTags: (imageRepo: string, registryId?: number, appEnvId?: number, q?: string) =>
    api.get<{ tags: string[]; harbor_enabled: boolean; registry_id?: number | null }>(
      '/pipeline/harbor/tags',
      {
        params: {
          image_repo: imageRepo,
          registry_id: registryId,
          app_env_id: appEnvId,
          q: q?.trim() || undefined,
        },
      },
    ),
  gitRefs: (projectId: number, appEnvId: number, q?: string) =>
    api.get<{ repo_url: string; refs: Array<{ name: string; ref_type: 'tag' | 'branch' }> }>(
      '/pipeline/git/refs',
      {
        params: {
          project_id: projectId,
          app_env_id: appEnvId,
          q: q?.trim() || undefined,
        },
      },
    ),
  buildLanguages: () =>
    api.get<{ platform: Record<string, string>; languages: Record<string, string[]> }>(
      '/pipeline/build/languages',
    ),
  harborRepos: (q: string, registryId?: number) =>
    api.get<{ keyword: string; repositories: RegistryRepoItem[] }>('/registries/search/repos', {
      params: { q, registry_id: registryId },
    }),
  trigger: (projectId: number, data: object) =>
    api.post<PipelineRun>('/pipeline/trigger', data, { params: { project_id: projectId }, timeout: 30000 }),
  rollback: (projectId: number, runId: number) =>
    api.post<PipelineRun>(`/pipeline/runs/${runId}/rollback`, null, { params: { project_id: projectId } }),
  cancel: (projectId: number, runId: number) =>
    api.post<PipelineRun>(`/pipeline/runs/${runId}/cancel`, null, { params: { project_id: projectId } }),
  approve: (projectId: number, runId: number, data: { verification_code: string; comment?: string }) =>
    api.post<PipelineRun>(`/pipeline/runs/${runId}/approve`, data, { params: { project_id: projectId } }),
  resendApprovalCode: (projectId: number, runId: number) =>
    api.post<PipelineRun>(`/pipeline/runs/${runId}/resend-approval-code`, null, {
      params: { project_id: projectId },
    }),
  reject: (projectId: number, runId: number, data?: { comment?: string }) =>
    api.post<PipelineRun>(`/pipeline/runs/${runId}/reject`, data || {}, { params: { project_id: projectId } }),
}

export function pipelineWsUrl(projectId: number, runId: number): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const host = window.location.host
  return `${proto}//${host}/api/v1/pipeline/ws/${runId}?project_id=${projectId}`
}

export interface TerminalHost {
  id: number
  name: string
  hostname: string
  port: number
  host_type: string
  jump_host_name?: string
  has_credential?: boolean
}

export const terminalApi = {
  hosts: () => api.get<TerminalHost[]>('/terminal/hosts'),
  dangerousPatterns: () => api.get('/terminal/dangerous-patterns'),
}

export interface JobHost {
  id: number
  name: string
  hostname: string
  port: number
  host_type: string
  has_credential: boolean
}

export interface JobTemplate {
  id: number
  name: string
  script: string
  description?: string
  timeout_seconds: number
  created_by: number
  created_at: string
  updated_at: string
}

export interface JobHostResult {
  id: number
  host_id: number
  host_name?: string
  hostname?: string
  status: string
  exit_code?: number
  output?: string
  started_at?: string
  finished_at?: string
}

export interface JobRun {
  id: number
  name: string
  script: string
  template_id?: number
  host_ids: number[]
  timeout_seconds: number
  status: string
  triggered_by: number
  created_at: string
  finished_at?: string
  results?: JobHostResult[]
}

export const jobsApi = {
  hosts: () => api.get<JobHost[]>('/jobs/hosts'),
  templates: () => api.get<JobTemplate[]>('/jobs/templates'),
  createTemplate: (data: object) => api.post<JobTemplate>('/jobs/templates', data),
  updateTemplate: (id: number, data: object) => api.put<JobTemplate>(`/jobs/templates/${id}`, data),
  deleteTemplate: (id: number) => api.delete(`/jobs/templates/${id}`),
  runs: () => api.get<JobRun[]>('/jobs/runs'),
  getRun: (id: number) => api.get<JobRun>(`/jobs/runs/${id}`),
  trigger: (data: object) => api.post<JobRun>('/jobs/runs', data),
}

export interface SftpEntry {
  name: string
  path: string
  size: number
  is_dir: boolean
  mtime?: string
}

export interface SftpListResult {
  path: string
  parent?: string
  entries: SftpEntry[]
}

export const sftpApi = {
  list: (hostId: number, path = '/') =>
    api.get<SftpListResult>(`/sftp/${hostId}/list`, { params: { path } }),
  mkdir: (hostId: number, path: string, name: string) =>
    api.post(`/sftp/${hostId}/mkdir`, { path, name }),
  rename: (hostId: number, oldPath: string, newPath: string) =>
    api.post(`/sftp/${hostId}/rename`, { old_path: oldPath, new_path: newPath }),
  read: (hostId: number, path: string) =>
    api.get<{ path: string; content: string; size: number }>(`/sftp/${hostId}/read`, { params: { path } }),
  write: (hostId: number, path: string, content: string) =>
    api.put(`/sftp/${hostId}/write`, { path, content }),
  download: async (hostId: number, path: string) => {
    const res = await api.get(`/sftp/${hostId}/download`, { params: { path }, responseType: 'blob' })
    return res.data as Blob
  },
  upload: (hostId: number, path: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post(`/sftp/${hostId}/upload`, form, {
      params: { path },
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
}

export interface SystemSettingField {
  key: string
  label: string
  value: string | boolean | number | null
  raw_empty: boolean
  source: string
  type: string
  options?: string[] | null
  secret: boolean
  masked: boolean
  restart_required: boolean
  placeholder?: string | null
  hint?: string | null
}

export interface SystemSettingGroup {
  key: string
  title: string
  fields: SystemSettingField[]
}

export interface SystemSettings {
  groups: SystemSettingGroup[]
}

export interface CeleryWorkerStatus {
  name: string
  status: string
}

export interface CeleryStatus {
  enabled: boolean
  fallback_local_enabled: boolean
  redis_configured: boolean
  broker_configured: boolean
  broker_reachable: boolean
  worker_online: boolean
  workers: CeleryWorkerStatus[]
  worker_concurrency: number
  worker_replicas: number
  worker_process_count: number
  running_container_count: number
  container_count: number
  deploy_diagnostics?: Record<string, unknown>
  summary: string
}

export interface CeleryApplyResult {
  ok: boolean
  concurrency: number
  replicas: number
  restarted: number
  worker_containers: number
  running_containers: number
  message: string
  diagnostics?: Record<string, unknown>
}

export interface EnvDefinition {
  code: string
  label: string
}

export interface PlatformBranding {
  name: string
  subtitle: string
  tagline: string
  logo_abbr: string
  logo_url?: string | null
  terminal_watermark_enabled?: boolean
}

export const settingsApi = {
  get: () => api.get<SystemSettings>('/system/settings'),
  getCeleryStatus: () => api.get<CeleryStatus>('/system/settings/celery-status'),
  applyCelery: () => api.post<CeleryApplyResult>('/system/settings/apply-celery'),
  getBranding: () => api.get<PlatformBranding>('/system/branding'),
  getEnvDefinitions: () => api.get<EnvDefinition[]>('/system/env-definitions'),
  update: (values: Record<string, string | boolean | number | null>) =>
    api.put<SystemSettings>('/system/settings', { values }),
  uploadLogo: (file: File) => {
    const form = new FormData()
    form.append('file', file)
    return api.post<PlatformBranding>('/system/settings/platform-logo', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
  deleteLogo: () => api.delete<{ message: string }>('/system/settings/platform-logo'),
  testLdap: (values?: Record<string, string | boolean | number | null>) =>
    api.post<{ message: string }>('/system/settings/test-ldap', { values: values || {} }),
  testWebhook: (values?: Record<string, string | boolean | number | null>) =>
    api.post<{ message: string }>('/system/settings/test-webhook', { values: values || {} }),
}
