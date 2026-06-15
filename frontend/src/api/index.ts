import api from './http'
import type { PermissionNavGroup } from '@/config/permissionNavGroups'
import { appendCsrfQuery } from '@/utils/csrf'
import { assertSafeRemotePath, safeRemoteName } from '@/utils/sftpPath'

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
  auth_source?: string
  is_active?: boolean
  is_superuser: boolean
  permissions: string[]
  roles: Array<{ id: number; name: string }>
  created_at?: string
}

export interface EditionInfo {
  edition: string
  label: string
  features: Record<string, boolean>
}

export interface AppEnvHostBinding {
  id?: number
  host_id: number
  host_name?: string | null
  config: Record<string, unknown> | null
}

export interface AppEnvNodeBinding {
  id?: number
  node_id: number
  node_name?: string | null
  node_path?: string | null
  config: Record<string, unknown> | null
}

export interface AppEnv {
  id: number
  app_id: number
  env_name: string
  deploy_type?: 'docker' | 'git' | 'k8s'
  registry_id?: number | null
  registry_name?: string | null
  image_repo?: string
  git_repo_url?: string | null
  git_registry_id?: number | null
  git_registry_name?: string | null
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
  // k8s deployment fields
  kubeconfig_id?: number | null
  kubeconfig_context?: string | null
  k8s_namespace?: string | null
  k8s_service_enabled?: boolean
  k8s_service_type?: string | null
  k8s_service_port?: number | null
  k8s_replicas?: number
  k8s_strategy?: string
  k8s_canary_weight?: number | null
  k8s_health_check_path?: string | null
  k8s_readiness_probe_delay?: number | null
  k8s_configmap_enabled?: boolean
  k8s_configmap_data?: Record<string, unknown> | null
  k8s_pvc_enabled?: boolean
  k8s_pvc_size?: string | null
  k8s_pvc_storage_class?: string | null
  k8s_volume_mount_path?: string | null
  image_pull_secret_name?: string | null
  container_port?: number
  health_check_url?: string
  port_mappings?: string
  network_mode?: string
  container_args?: string
  env_vars?: Record<string, string> | null
  volumes?: Array<{ source: string; target: string }> | null
  host_ids: number[]
  node_ids?: number[]
  host_names?: string[]
  node_names?: string[]
  host_bindings?: AppEnvHostBinding[]
  node_bindings?: AppEnvNodeBinding[]
  resolved_host_count?: number
}

export interface AppEnvCreate {
  deploy_type?: 'docker' | 'git' | 'k8s'
  env_name: string
  registry_id?: number | null
  image_repo?: string
  git_repo_url?: string
  git_registry_id?: number | null
  git_workdir?: string
  git_ref_mode?: 'tag' | 'branch' | 'both'
  git_ref_filter?: string
  image_tag_filter?: string
  build_language?: string
  build_language_version?: string
  auto_install_runtime?: boolean
  build_container_image?: string
  build_script?: string
  publish_target?: 'local' | 'remote'
  publish_mode?: string
  approval_required?: boolean
  deploy_online_hosts_only?: boolean
  binary_artifact_path?: string
  deploy_script?: string
  // k8s deployment fields
  kubeconfig_id?: number | null
  kubeconfig_context?: string | null
  k8s_namespace?: string | null
  k8s_service_enabled?: boolean
  k8s_service_type?: string | null
  k8s_service_port?: number | null
  k8s_replicas?: number
  k8s_strategy?: string
  k8s_canary_weight?: number | null
  k8s_health_check_path?: string | null
  k8s_readiness_probe_delay?: number | null
  k8s_configmap_enabled?: boolean
  k8s_configmap_data?: Record<string, unknown> | null
  k8s_pvc_enabled?: boolean
  k8s_pvc_size?: string | null
  k8s_pvc_storage_class?: string | null
  k8s_volume_mount_path?: string | null
  image_pull_secret_name?: string | null
  container_port?: number
  health_check_url?: string
  port_mappings?: string
  network_mode?: string
  container_args?: string
  env_vars?: Record<string, string> | null
  volumes?: Array<{ source: string; target: string }> | null
  host_ids?: number[]
  node_ids?: number[]
  host_bindings?: Array<{ host_id: number; config: any }>
  node_bindings?: Array<{ node_id: number; config: any }>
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
  deploy_type?: 'docker' | 'git' | 'k8s'
  git_ref_type?: 'tag' | 'branch' | null
  build_number?: number | null
  build_id?: string | null
  publish_target?: 'local' | 'remote' | null
  artifact_type?: 'binary' | 'docker' | null
  git_commit_sha?: string | null
  resolved_image_ref?: string | null
  artifact_path?: string | null
  rollback_source_run_id?: number | null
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

export interface PipelineArtifactVersion {
  run_id: number
  build_number?: number | null
  image_tag: string
  deploy_type?: 'docker' | 'git' | 'k8s'
  git_ref_type?: 'tag' | 'branch' | null
  git_commit_sha?: string | null
  resolved_image_ref?: string | null
  artifact_type?: 'binary' | 'docker' | null
  artifact_path?: string | null
  created_at: string
  triggered_by_username?: string | null
  is_latest_success?: boolean
}

export const authApi = {
  fetchCsrf: () => api.get<{ csrf_token: string }>('/auth/csrf'),
  login: (data: LoginPayload) => api.post('/auth/login', data),
  logout: () => api.post('/auth/logout'),
  me: () => api.get<UserInfo>('/auth/me'),
  updateProfile: (data: { display_name?: string; email?: string }) =>
    api.patch<UserInfo>('/auth/me', data),
  changePassword: (data: { current_password: string; new_password: string }) =>
    api.post<{ message: string }>('/auth/change-password', data),
  menus: () => api.get<MenuItem[]>('/auth/menus'),
  edition: () => api.get<EditionInfo>('/auth/edition'),
}

export interface DashboardStats {
  project_count: number
  host_count: number
  host_online_count: number
  host_offline_count: number
  host_unknown_count: number
  host_online_rate: number | null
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
  copyEnv: (
    projectId: number,
    appId: number,
    envId: number,
    data: { target_project_ids: number[] },
  ) =>
    api.post<{
      items: Array<{
        project_id: number
        project_name: string
        app_id: number
        app_name: string
        env_id: number
        env_name: string
      }>
    }>(`/projects/${projectId}/apps/${appId}/envs/${envId}/copy`, data),
  updateEnv: (projectId: number, appId: number, envId: number, data: object) =>
    api.put(`/projects/${projectId}/apps/${appId}/envs/${envId}`, data),
  deleteEnv: (projectId: number, appId: number, envId: number) =>
    api.delete<{ message: string }>(`/projects/${projectId}/apps/${appId}/envs/${envId}`),
  updateEnvHostBinding: (
    projectId: number,
    appId: number,
    envId: number,
    bindingId: number,
    data: { config: Record<string, unknown> | null },
  ) => api.put(`/projects/${projectId}/apps/${appId}/envs/${envId}/host-bindings/${bindingId}`, data),
  updateEnvNodeBinding: (
    projectId: number,
    appId: number,
    envId: number,
    bindingId: number,
    data: { config: Record<string, unknown> | null },
  ) => api.put(`/projects/${projectId}/apps/${appId}/envs/${envId}/node-bindings/${bindingId}`, data),
}

export const cmdbApi = {
  tree: () => api.get('/cmdb/nodes/tree'),
  nodeOptions: () => api.get<CmdbNodeOption[]>('/cmdb/nodes/options'),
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
  probeHosts: (data?: { host_ids?: number[] }) =>
    api.post<{ total: number; online: number; offline: number; results: Array<{
      host_id: number
      host_name: string
      is_alive: boolean
      probe_method: string
      error?: string | null
      last_probed_at?: string | null
    }> }>('/cmdb/hosts/probe', data || {}),
  probeHost: (hostId: number) => api.post(`/cmdb/hosts/${hostId}/probe`),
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

export interface AccessRequest {
  id: number
  applicant_id: number
  applicant_name?: string | null
  applicant_display_name?: string | null
  project_id: number
  project_name?: string | null
  reason: string
  status: 'pending' | 'approved' | 'rejected' | 'cancelled'
  target_host_ids: number[]
  target_app_ids: number[]
  target_host_labels: string[]
  target_app_labels: string[]
  allow_actions: string[]
  approver_id?: number | null
  approver_name?: string | null
  approve_comment?: string | null
  grant_duration?: string | null
  grant_duration_label?: string | null
  grant_expires_at?: string | null
  grant_ids: number[]
  created_at: string
  updated_at: string
  resolved_at?: string | null
}

export const accessRequestApi = {
  list: (scope: 'mine' | 'pending' | 'all' = 'mine') =>
    api.get<AccessRequest[]>(`/access-requests?scope=${scope}`),
  projects: () => api.get<AssetGrantProject[]>('/access-requests/projects'),
  resources: (projectId: number) =>
    api.get<AssetGrantResources>(`/access-requests/resources?project_id=${projectId}`),
  hostActions: () => api.get<{ host: AssetGrantAction[] }>('/access-requests/actions'),
  durations: () => api.get<Array<{ value: string; label: string }>>('/access-requests/durations'),
  create: (data: object) => api.post<AccessRequest>('/access-requests', data),
  approve: (id: number, data: { comment?: string; duration?: string }) =>
    api.post<AccessRequest>(`/access-requests/${id}/approve`, data),
  reject: (id: number, data: { comment?: string }) =>
    api.post<AccessRequest>(`/access-requests/${id}/reject`, data),
  cancel: (id: number) => api.post<AccessRequest>(`/access-requests/${id}/cancel`),
}

export interface CmdbSyncResult {
  created: number
  updated: number
  total_fetched: number
  errors: string[]
}

export interface CmdbNodeOption {
  id: number
  project_id: number
  project_name: string
  label: string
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
  description?: string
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
  deleteRole: (id: number) => api.delete<{ message: string }>(`/rbac/roles/${id}`),
  permissions: () => api.get<RbacPermission[]>('/rbac/permissions'),
  permissionNavGroups: () => api.get<PermissionNavGroup[]>('/rbac/permission-nav-groups'),
}

export interface AuditLog {
  id: number
  user_id?: number
  username?: string
  action: string
  action_label?: string
  resource_type?: string
  resource_id?: string
  host_id?: number
  host_name?: string
  detail?: Record<string, unknown>
  ip_address?: string
  created_at: string
}

export interface AuditAction {
  action: string
  label: string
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
  provider: 'harbor' | 'aliyun' | 'tencent' | 'git'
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
  actions: () => api.get<{ items: AuditAction[] }>('/audit/actions'),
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
  artifactVersions: (projectId: number, appEnvId: number) =>
    api.get<PipelineArtifactVersion[]>('/pipeline/artifact-versions', {
      params: { project_id: projectId, app_env_id: appEnvId },
    }),
  rollbackToVersion: (projectId: number, appEnvId: number, targetRunId: number) =>
    api.post<PipelineRun>(
      '/pipeline/rollback-to-version',
      { app_env_id: appEnvId, target_run_id: targetRunId },
      { params: { project_id: projectId }, timeout: 30000 },
    ),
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

export function pipelineWsUrl(runId: number): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const host = window.location.host
  const base = `${proto}//${host}/api/v1/pipeline/ws/${runId}`
  return appendCsrfQuery(base)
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

export interface JobMarketplaceCategory {
  key: string
  label: string
}

export interface JobMarketplaceCategoryAdmin extends JobMarketplaceCategory {
  id: number
  sort_order: number
  is_active: boolean
}

export interface JobMarketplaceTemplate {
  key: string
  name: string
  category: string
  category_label: string
  description: string
  script: string
  timeout_seconds: number
  tags: string[]
}

export interface JobMarketplaceTemplateAdmin extends JobMarketplaceTemplate {
  id: number
  sort_order: number
  is_active: boolean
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
  schedule_id?: number
  host_ids: number[]
  timeout_seconds: number
  status: string
  triggered_by: number
  created_at: string
  finished_at?: string
  results?: JobHostResult[]
}

export interface JobSchedule {
  id: number
  name: string
  description?: string
  template_id?: number
  script: string
  host_ids: number[]
  timeout_seconds: number
  cron_expression: string
  timezone: string
  is_enabled: boolean
  created_by: number
  last_run_at?: string
  last_run_status?: string
  last_job_run_id?: number
  next_run_at?: string
  created_at: string
  updated_at: string
}

export const CRON_PRESETS = [
  { label: '每小时整点', value: '0 * * * *' },
  { label: '每天 02:00', value: '0 2 * * *' },
  { label: '每周一 02:00', value: '0 2 * * 1' },
  { label: '每月 1 日 02:00', value: '0 2 1 * *' },
] as const

export const jobsApi = {
  hosts: () => api.get<JobHost[]>('/jobs/hosts'),
  templates: () => api.get<JobTemplate[]>('/jobs/templates'),
  createTemplate: (data: object) => api.post<JobTemplate>('/jobs/templates', data),
  updateTemplate: (id: number, data: object) => api.put<JobTemplate>(`/jobs/templates/${id}`, data),
  deleteTemplate: (id: number) => api.delete(`/jobs/templates/${id}`),
  marketplaceCategories: () => api.get<JobMarketplaceCategory[]>('/jobs/template-marketplace/categories'),
  marketplaceTemplates: (params?: { category?: string; q?: string }) =>
    api.get<JobMarketplaceTemplate[]>('/jobs/template-marketplace', { params }),
  importMarketplaceTemplate: (key: string) =>
    api.post<JobTemplate>(`/jobs/template-marketplace/${key}/import`),
  adminMarketplaceCategories: () =>
    api.get<JobMarketplaceCategoryAdmin[]>('/jobs/template-marketplace/admin/categories'),
  createMarketplaceCategory: (data: object) =>
    api.post<JobMarketplaceCategoryAdmin>('/jobs/template-marketplace/admin/categories', data),
  updateMarketplaceCategory: (id: number, data: object) =>
    api.put<JobMarketplaceCategoryAdmin>(`/jobs/template-marketplace/admin/categories/${id}`, data),
  deleteMarketplaceCategory: (id: number) =>
    api.delete(`/jobs/template-marketplace/admin/categories/${id}`),
  adminMarketplaceTemplates: () =>
    api.get<JobMarketplaceTemplateAdmin[]>('/jobs/template-marketplace/admin/templates'),
  createMarketplaceTemplate: (data: object) =>
    api.post<JobMarketplaceTemplateAdmin>('/jobs/template-marketplace/admin/templates', data),
  updateMarketplaceTemplate: (id: number, data: object) =>
    api.put<JobMarketplaceTemplateAdmin>(`/jobs/template-marketplace/admin/templates/${id}`, data),
  deleteMarketplaceTemplate: (id: number) =>
    api.delete(`/jobs/template-marketplace/admin/templates/${id}`),
  runs: () => api.get<JobRun[]>('/jobs/runs'),
  scheduleRuns: () => api.get<JobRun[]>('/jobs/schedules/runs'),
  getRun: (id: number) => api.get<JobRun>(`/jobs/runs/${id}`),
  trigger: (data: object) => api.post<JobRun>('/jobs/runs', data),
  schedules: () => api.get<JobSchedule[]>('/jobs/schedules'),
  createSchedule: (data: object) => api.post<JobSchedule>('/jobs/schedules', data),
  updateSchedule: (id: number, data: object) => api.put<JobSchedule>(`/jobs/schedules/${id}`, data),
  deleteSchedule: (id: number) => api.delete(`/jobs/schedules/${id}`),
  runScheduleNow: (id: number) => api.post<JobRun>(`/jobs/schedules/${id}/run-now`),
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

export interface SftpUploadInitResult {
  upload_id: string
  chunk_size: number
  received_bytes: number
  total_size: number
  resumed: boolean
}

export const SFTP_CHUNKED_THRESHOLD = 5 * 1024 * 1024

function sftpUploadStorageKey(hostId: number, path: string, file: File) {
  return `sftp-upload:${hostId}:${path}:${file.name}:${file.size}:${file.lastModified}`
}

export const sftpApi = {
  list: (hostId: number, path = '/') =>
    api.get<SftpListResult>(`/sftp/${hostId}/list`, { params: { path: assertSafeRemotePath(path) } }),
  mkdir: (hostId: number, path: string, name: string) =>
    api.post(`/sftp/${hostId}/mkdir`, { path: assertSafeRemotePath(path), name: safeRemoteName(name) }),
  rename: (hostId: number, oldPath: string, newPath: string) =>
    api.post(`/sftp/${hostId}/rename`, {
      old_path: assertSafeRemotePath(oldPath),
      new_path: assertSafeRemotePath(newPath),
    }),
  read: (hostId: number, path: string) =>
    api.get<{ path: string; content: string; size: number }>(`/sftp/${hostId}/read`, {
      params: { path: assertSafeRemotePath(path) },
    }),
  write: (hostId: number, path: string, content: string) =>
    api.put(`/sftp/${hostId}/write`, { path: assertSafeRemotePath(path), content }),
  download: async (hostId: number, path: string) => {
    const res = await api.get(`/sftp/${hostId}/download`, {
      params: { path: assertSafeRemotePath(path) },
      responseType: 'blob',
    })
    return res.data as Blob
  },
  upload: (
    hostId: number,
    path: string,
    file: File,
    onProgress?: (percent: number, phase: 'uploading' | 'processing') => void,
  ) => {
    const form = new FormData()
    form.append('file', file)
    return api.post(`/sftp/${hostId}/upload`, form, {
      params: { path: assertSafeRemotePath(path) },
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 0,
      onUploadProgress: (ev) => {
        if (!onProgress || !ev.total) return
        const ratio = ev.loaded / ev.total
        // 客户端发完只占一部分；剩余进度留给服务端落盘 + SFTP 写入
        if (ratio >= 1) {
          onProgress(90, 'processing')
        } else {
          onProgress(Math.round(ratio * 90), 'uploading')
        }
      },
    })
  },
  initUpload: (
    hostId: number,
    path: string,
    filename: string,
    totalSize: number,
    uploadId?: string,
  ) =>
    api.post<SftpUploadInitResult>(`/sftp/${hostId}/upload/init`, {
      path: assertSafeRemotePath(path),
      filename: safeRemoteName(filename),
      total_size: totalSize,
      upload_id: uploadId || undefined,
    }),
  uploadChunk: (hostId: number, uploadId: string, offset: number, chunk: Blob) => {
    const form = new FormData()
    form.append('chunk', chunk)
    return api.post<{ upload_id: string; received_bytes: number; total_size: number }>(
      `/sftp/${hostId}/upload/${uploadId}/chunk`,
      form,
      {
        params: { offset },
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 0,
      },
    )
  },
  completeUpload: (hostId: number, uploadId: string) =>
    api.post<{ message: string }>(`/sftp/${hostId}/upload/${uploadId}/complete`, null, { timeout: 0 }),
  cancelUpload: (hostId: number, uploadId: string) =>
    api.delete<{ message: string }>(`/sftp/${hostId}/upload/${uploadId}`),
  uploadChunked: async (
    hostId: number,
    path: string,
    file: File,
    onProgress?: (percent: number, phase: 'uploading' | 'processing') => void,
    onResume?: (receivedBytes: number) => void,
  ) => {
    const storageKey = sftpUploadStorageKey(hostId, path, file)
    const resumeId = localStorage.getItem(storageKey) || undefined
    const { data: init } = await sftpApi.initUpload(hostId, path, file.name, file.size, resumeId)
    localStorage.setItem(storageKey, init.upload_id)
    if (init.resumed && init.received_bytes > 0) {
      onResume?.(init.received_bytes)
    }
    let received = init.received_bytes
    const chunkSize = init.chunk_size
    while (received < file.size) {
      const chunk = file.slice(received, Math.min(received + chunkSize, file.size))
      const { data: part } = await sftpApi.uploadChunk(hostId, init.upload_id, received, chunk)
      received = part.received_bytes
      onProgress?.(Math.round((received / file.size) * 90), 'uploading')
    }
    onProgress?.(90, 'processing')
    const result = await sftpApi.completeUpload(hostId, init.upload_id)
    localStorage.removeItem(storageKey)
    return result
  },
  uploadFile: async (
    hostId: number,
    path: string,
    file: File,
    onProgress?: (percent: number, phase: 'uploading' | 'processing') => void,
    onResume?: (receivedBytes: number) => void,
  ) => {
    if (file.size >= SFTP_CHUNKED_THRESHOLD) {
      return sftpApi.uploadChunked(hostId, path, file, onProgress, onResume)
    }
    return sftpApi.upload(hostId, path, file, onProgress)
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
  worker_runtime_concurrency?: number | null
  worker_active_tasks?: number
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
  copyright_text?: string
  logo_abbr: string
  logo_url?: string | null
  timezone?: string
  terminal_watermark_enabled?: boolean
  sftp_max_upload_mb?: number
  sftp_max_read_kb?: number
  platform_logo_max_mb?: number
  http_max_body_mb?: number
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

export interface NotificationItem {
  id: number
  user_id: number
  type: string
  title: string
  content: string | null
  resource_type: string
  resource_id: number
  is_read: boolean
  created_at: string
}

export const notificationApi = {
  list: (params?: { page?: number; page_size?: number; unread_only?: boolean }) =>
    api.get<{ items: NotificationItem[]; total: number }>('/notifications', { params }),
  unreadCount: () => api.get<{ count: number }>('/notifications/unread-count'),
  markAsRead: (id: number) => api.put<{ message: string }>(`/notifications/${id}/read`),
  markAllAsRead: () => api.put<{ message: string }>('/notifications/read-all'),
}
