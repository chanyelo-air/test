from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class CsrfTokenOut(BaseModel):
    csrf_token: str


class TokenPayload(BaseModel):
    sub: str


class LoginRequest(BaseModel):
    username: str
    password: str
    auth_type: str = Field(default="local", pattern="^(local|ldap)$")
    captcha_id: str | None = None
    captcha_code: str | None = None


class LoginCaptchaOut(BaseModel):
    captcha_id: str
    image: str


class LoginStatusOut(BaseModel):
    captcha_required: bool


class UserBase(BaseModel):
    username: str
    email: str | None = None
    display_name: str | None = None
    is_active: bool = True


class UserCreate(UserBase):
    password: str = Field(min_length=8, max_length=128)
    role_ids: list[int] = []


class UserUpdate(BaseModel):
    email: str | None = None
    display_name: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role_ids: list[int] | None = None


class ProfileUpdate(BaseModel):
    email: str | None = None
    display_name: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(UserBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    auth_source: str
    is_superuser: bool
    roles: list["RoleOut"] = []
    permissions: list[str] = []
    created_at: datetime


class RoleBase(BaseModel):
    name: str
    description: str | None = None


class RoleCreate(RoleBase):
    permission_ids: list[int] = []


class RoleUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    permission_ids: list[int] | None = None


class RoleOut(RoleBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    permissions: list["PermissionOut"] = []


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    module: str
    description: str | None = None


class PermissionNavLabelOut(BaseModel):
    name: str | None = None
    description: str | None = None


class PermissionNavChildOut(BaseModel):
    title: str
    codes: list[str]
    labels: dict[str, PermissionNavLabelOut] = Field(default_factory=dict)


class PermissionNavGroupOut(BaseModel):
    key: str
    title: str
    codes: list[str] = []
    children: list[PermissionNavChildOut] = []

class MenuItem(BaseModel):
    path: str
    title: str
    icon: str | None = None
    permission: str | None = None
    children: list["MenuItem"] = []


class CmdbNodeCreate(BaseModel):
    parent_id: int | None = None
    name: str
    description: str | None = None
    sort_order: int = 0


class CmdbNodeUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    sort_order: int | None = None
    parent_id: int | None = None


class CmdbNodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    name: str
    path: str
    sort_order: int
    description: str | None
    children: list["CmdbNodeOut"] = []


class CmdbNodeOptionOut(BaseModel):
    id: int
    project_id: int
    project_name: str
    label: str


class CredentialCreate(BaseModel):
    name: str
    cred_type: str
    username: str | None = None
    secret: str
    passphrase: str | None = None
    description: str | None = None


class CredentialUpdate(BaseModel):
    name: str | None = None
    username: str | None = None
    secret: str | None = None
    passphrase: str | None = None
    description: str | None = None


class CredentialValidate(BaseModel):
    secret: str
    passphrase: str | None = None


class CredentialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    cred_type: str
    username: str | None
    description: str | None
    created_at: datetime


class CredentialListOut(BaseModel):
    items: list[CredentialOut]
    total: int


class SecretCopyBody(BaseModel):
    target_project_ids: list[int]


class SecretCopyItemOut(BaseModel):
    project_id: int
    project_name: str
    id: int
    name: str


class SecretCopyOut(BaseModel):
    items: list[SecretCopyItemOut]


class HostCreate(BaseModel):
    node_id: int
    name: str
    hostname: str
    port: int = 22
    host_type: str = "direct"
    jump_host_id: int | None = None
    credential_id: int | None = None
    inner_ip: str | None = None
    outer_ip: str | None = None
    meta: dict[str, Any] | None = None


class HostUpdate(BaseModel):
    node_id: int | None = None
    name: str | None = None
    hostname: str | None = None
    port: int | None = None
    host_type: str | None = None
    jump_host_id: int | None = None
    credential_id: int | None = None
    inner_ip: str | None = None
    outer_ip: str | None = None
    meta: dict[str, Any] | None = None


class HostMoveBody(BaseModel):
    host_ids: list[int]
    target_node_id: int


class HostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    node_id: int
    name: str
    hostname: str
    port: int
    host_type: str
    jump_host_id: int | None
    credential_id: int | None
    inner_ip: str | None
    outer_ip: str | None
    is_alive: bool
    last_probed_at: datetime | None = None
    meta: dict[str, Any] | None = None


class HostListOut(HostOut):
    jump_host_name: str | None = None
    credential_name: str | None = None
    node_name: str | None = None


class AssetGrantBatchCreate(BaseModel):
    grantee_type: str
    grantee_id: int
    target_host_ids: list[int] = Field(default_factory=list)
    target_app_ids: list[int] = Field(default_factory=list)
    target_job_ids: list[int] = Field(default_factory=list)
    target_database_ids: list[int] = Field(default_factory=list)
    allow_actions: list[str] = Field(default_factory=list)
    database_allow_actions: list[str] = Field(default_factory=list)


class AssetGrantCreate(BaseModel):
    grantee_type: str
    grantee_id: int
    target_type: str
    target_project_id: int | None = None
    target_node_id: int | None = None
    target_host_id: int | None = None
    target_app_id: int | None = None
    target_job_id: int | None = None
    target_database_id: int | None = None
    allow_actions: list[str]


class AssetGrantOut(BaseModel):
    id: int
    grantee_type: str
    grantee_id: int
    target_type: str
    target_project_id: int | None = None
    target_node_id: int | None = None
    target_host_id: int | None = None
    target_app_id: int | None = None
    target_job_id: int | None = None
    target_database_id: int | None = None
    allow_actions: list[str]
    target_label: str = ""
    project_id: int | None = None
    project_name: str | None = None
    expires_at: datetime | None = None


class AssetGrantResourcesOut(BaseModel):
    project: dict
    hosts: list[dict]
    apps: list[dict]
    jobs: list[dict]
    databases: list[dict] = Field(default_factory=list)


class AccessRequestCreate(BaseModel):
    project_id: int
    target_host_ids: list[int] = Field(default_factory=list)
    target_app_ids: list[int] = Field(default_factory=list)
    target_database_ids: list[int] = Field(default_factory=list)
    allow_actions: list[str] = Field(default_factory=list)
    database_allow_actions: list[str] = Field(default_factory=list)
    reason: str


class AccessRequestDecision(BaseModel):
    comment: str | None = None
    duration: str = Field(
        default="1d",
        pattern=r"^(1h|2h|4h|8h|1d|3d|7d|30d|permanent)$",
        description="授权有效期：1h/2h/4h/8h/1d/3d/7d/30d/permanent",
    )


class AccessRequestDurationOption(BaseModel):
    value: str
    label: str


class AccessRequestOut(BaseModel):
    id: int
    applicant_id: int
    applicant_name: str | None = None
    applicant_display_name: str | None = None
    project_id: int
    project_name: str | None = None
    reason: str
    status: str
    target_host_ids: list[int]
    target_app_ids: list[int]
    target_database_ids: list[int] = Field(default_factory=list)
    target_host_labels: list[str] = Field(default_factory=list)
    target_app_labels: list[str] = Field(default_factory=list)
    target_database_labels: list[str] = Field(default_factory=list)
    allow_actions: list[str]
    database_allow_actions: list[str] = Field(default_factory=list)
    approver_id: int | None = None
    approver_name: str | None = None
    approve_comment: str | None = None
    grant_duration: str | None = None
    grant_duration_label: str | None = None
    grant_expires_at: datetime | None = None
    grant_ids: list[int] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None


class SqlChangeRequestCreate(BaseModel):
    project_id: int
    instance_id: int
    db_name: str | None = None
    sql_text: str
    rollback_sql: str | None = None
    reason: str
    batch_instance_ids: list[int] = Field(default_factory=list)
    execute_at: datetime | None = None
    source: str = "ticket_page"


class SqlChangeRequestDecision(BaseModel):
    comment: str | None = None
    delete_confirmed: bool = False


class SqlChangeRequestOut(BaseModel):
    id: int
    applicant_id: int
    applicant_name: str | None = None
    applicant_display_name: str | None = None
    project_id: int
    project_name: str | None = None
    instance_id: int
    instance_name: str | None = None
    instance_db_type: str | None = None
    batch_instance_ids: list[int] = Field(default_factory=list)
    batch_instance_labels: list[str] = Field(default_factory=list)
    db_name: str | None = None
    sql_text: str
    sql_preview: str
    rollback_sql: str | None = None
    reason: str
    risk_level: str
    status: str
    source: str
    preview_result: dict | None = None
    execution_result: dict | None = None
    execute_at: datetime | None = None
    approver_id: int | None = None
    approver_name: str | None = None
    approve_comment: str | None = None
    delete_confirmed: bool = False
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None
    executed_at: datetime | None = None


class SqlUploadOut(BaseModel):
    sql_text: str
    filename: str | None = None
    size_bytes: int


class ProjectCreate(BaseModel):
    name: str
    code: str
    description: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    is_active: bool | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    code: str
    description: str | None
    is_active: bool
    created_at: datetime


class ProjectMemberCreate(BaseModel):
    user_id: int
    role: str = "member"


class AppCreate(BaseModel):
    name: str
    description: str | None = None


class AppUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class AppCopyBody(BaseModel):
    target_project_ids: list[int]


class AppCopyItemOut(BaseModel):
    project_id: int
    project_name: str
    app_id: int
    app_name: str


class AppCopyOut(BaseModel):
    items: list[AppCopyItemOut]


class AppOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    name: str
    description: str | None
    created_at: datetime


class AppEnvCreate(BaseModel):
    env_name: str
    deploy_type: str = "docker"
    registry_id: int | None = None
    image_repo: str | None = None
    git_repo_url: str | None = None
    git_registry_id: int | None = None
    git_workdir: str | None = None
    git_ref_mode: str = "both"
    git_ref_filter: str | None = None
    image_tag_filter: str | None = None
    build_language: str | None = None
    build_language_version: str | None = None
    auto_install_runtime: bool = True
    build_container_image: str | None = None
    build_script: str | None = None
    publish_target: str = "remote"
    publish_mode: str = "auto"
    approval_required: bool = False
    binary_artifact_path: str | None = None
    deploy_script: str | None = None
    git_webhook_enabled: bool = False
    git_webhook_secret: str | None = None
    # k8s
    kubeconfig_id: int | None = None
    kubeconfig_context: str | None = None
    k8s_namespace: str | None = None
    k8s_service_enabled: bool = False
    k8s_service_type: str | None = "ClusterIP"
    k8s_service_port: int | None = None
    k8s_replicas: int = 1
    k8s_strategy: str = "rolling"
    k8s_canary_weight: int | None = None
    k8s_health_check_path: str | None = None
    k8s_readiness_probe_delay: int | None = None
    k8s_configmap_enabled: bool = False
    k8s_configmap_data: dict[str, Any] | None = None
    k8s_pvc_enabled: bool = False
    k8s_pvc_size: str | None = None
    k8s_pvc_storage_class: str | None = None
    k8s_volume_mount_path: str | None = None
    image_pull_secret_name: str | None = None
    container_port: int | None = None
    health_check_url: str | None = None
    port_mappings: str | None = None
    network_mode: str | None = None
    container_args: str | None = None
    env_vars: dict[str, Any] | None = None
    volumes: list[dict[str, Any]] | None = None
    host_ids: list[int] = []
    node_ids: list[int] = []
    host_bindings: list[dict[str, Any]] | None = None
    node_bindings: list[dict[str, Any]] | None = None


class AppEnvHostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    app_env_id: int
    host_id: int
    config: dict[str, Any] | None = None
    host_name: str | None = None


class AppEnvNodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    app_env_id: int
    node_id: int
    config: dict[str, Any] | None = None
    node_name: str | None = None
    node_path: str | None = None


class AppEnvHostUpdate(BaseModel):
    config: dict[str, Any] | None = None


class AppEnvOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    app_id: int
    env_name: str
    deploy_type: str = "docker"
    registry_id: int | None = None
    registry_name: str | None = None
    image_repo: str | None
    git_repo_url: str | None = None
    git_registry_id: int | None = None
    git_registry_name: str | None = None
    git_workdir: str | None = None
    git_ref_mode: str = "both"
    git_ref_filter: str | None = None
    image_tag_filter: str | None = None
    build_language: str | None = None
    build_language_version: str | None = None
    auto_install_runtime: bool = True
    build_container_image: str | None = None
    build_script: str | None = None
    publish_target: str = "remote"
    publish_mode: str = "auto"
    approval_required: bool = False
    binary_artifact_path: str | None = None
    deploy_script: str | None = None
    git_webhook_enabled: bool = False
    git_webhook_secret: str | None = None
    # k8s
    kubeconfig_id: int | None = None
    kubeconfig_context: str | None = None
    k8s_namespace: str | None = None
    k8s_service_enabled: bool = False
    k8s_service_type: str | None = "ClusterIP"
    k8s_service_port: int | None = None
    k8s_replicas: int = 1
    k8s_strategy: str = "rolling"
    k8s_canary_weight: int | None = None
    k8s_health_check_path: str | None = None
    k8s_readiness_probe_delay: int | None = None
    k8s_configmap_enabled: bool = False
    k8s_configmap_data: dict[str, Any] | None = None
    k8s_pvc_enabled: bool = False
    k8s_pvc_size: str | None = None
    k8s_pvc_storage_class: str | None = None
    k8s_volume_mount_path: str | None = None
    image_pull_secret_name: str | None = None
    container_port: int | None
    health_check_url: str | None
    port_mappings: str | None = None
    network_mode: str | None = None
    container_args: str | None = None
    env_vars: dict[str, Any] | None = None
    volumes: list[dict[str, Any]] | None = None
    host_ids: list[int] = []
    node_ids: list[int] = []
    host_names: list[str] = []
    node_names: list[str] = []
    host_bindings: list[AppEnvHostOut] = []
    node_bindings: list[AppEnvNodeOut] = []
    resolved_host_count: int = 0
    git_webhook_enabled: bool = False
    git_webhook_url: str | None = None
    git_webhook_has_secret: bool = False


class AppEnvUpdate(BaseModel):
    env_name: str | None = None
    deploy_type: str | None = None
    registry_id: int | None = None
    image_repo: str | None = None
    git_repo_url: str | None = None
    git_registry_id: int | None = None
    git_workdir: str | None = None
    git_ref_mode: str | None = None
    git_ref_filter: str | None = None
    image_tag_filter: str | None = None
    build_language: str | None = None
    build_language_version: str | None = None
    auto_install_runtime: bool | None = None
    build_container_image: str | None = None
    build_script: str | None = None
    publish_target: str | None = None
    publish_mode: str | None = None
    approval_required: bool | None = None
    binary_artifact_path: str | None = None
    deploy_script: str | None = None
    git_webhook_enabled: bool | None = None
    git_webhook_secret: str | None = None
    # k8s
    kubeconfig_id: int | None = None
    kubeconfig_context: str | None = None
    k8s_namespace: str | None = None
    k8s_service_enabled: bool | None = None
    k8s_service_type: str | None = None
    k8s_service_port: int | None = None
    k8s_replicas: int | None = None
    k8s_strategy: str | None = None
    k8s_canary_weight: int | None = None
    k8s_health_check_path: str | None = None
    k8s_readiness_probe_delay: int | None = None
    k8s_configmap_enabled: bool | None = None
    k8s_configmap_data: dict[str, Any] | None = None
    k8s_pvc_enabled: bool | None = None
    k8s_pvc_size: str | None = None
    k8s_pvc_storage_class: str | None = None
    k8s_volume_mount_path: str | None = None
    image_pull_secret_name: str | None = None
    container_port: int | None = None
    health_check_url: str | None = None
    port_mappings: str | None = None
    network_mode: str | None = None
    container_args: str | None = None
    env_vars: dict[str, Any] | None = None
    volumes: list[dict[str, Any]] | None = None
    host_ids: list[int] | None = None
    node_ids: list[int] | None = None
    host_bindings: list[dict[str, Any]] | None = None
    node_bindings: list[dict[str, Any]] | None = None


class AppEnvCopyBody(BaseModel):
    target_project_ids: list[int]


class AppEnvCopyItemOut(BaseModel):
    project_id: int
    project_name: str
    app_id: int
    app_name: str
    env_id: int
    env_name: str


class AppEnvCopyOut(BaseModel):
    items: list[AppEnvCopyItemOut]


class AppWithEnvsOut(AppOut):
    envs: list["AppEnvOut"] = []


class BuildLanguagesOut(BaseModel):
    platform: dict[str, str]
    languages: dict[str, list[str]]


class PipelineTrigger(BaseModel):
    app_env_id: int
    image_tag: str
    git_ref_type: str | None = None


class HostProbeBody(BaseModel):
    host_ids: list[int] = Field(default_factory=list)


class HostProbeResultOut(BaseModel):
    host_id: int
    host_name: str
    is_alive: bool
    probe_method: str
    error: str | None = None
    last_probed_at: datetime | None = None


class HostProbeBatchOut(BaseModel):
    total: int
    online: int
    offline: int
    results: list[HostProbeResultOut] = []


class GitRefOut(BaseModel):
    name: str
    ref_type: str


class GitRefsOut(BaseModel):
    repo_url: str
    refs: list[GitRefOut] = []


class PipelineApprovalBody(BaseModel):
    verification_code: str = Field(..., min_length=8, max_length=12)
    comment: str | None = None


class PipelineRejectBody(BaseModel):
    comment: str | None = None


class PipelineApprovalConfigOut(BaseModel):
    webhook_url: str | None = None
    webhook_type: str = "auto"
    effective_webhook_type: str | None = None
    source: str = "none"
    code_length: int
    code_ttl_seconds: int


class PipelineApprovalConfigUpdate(BaseModel):
    webhook_url: str | None = None
    webhook_type: str | None = None


class HarborTagsOut(BaseModel):
    image_repo: str
    tags: list[str]
    harbor_enabled: bool
    registry_id: int | None = None


class HarborRepoItem(BaseModel):
    image_repo: str
    project: str
    name: str


class HarborReposSearchOut(BaseModel):
    keyword: str
    harbor_enabled: bool
    repositories: list[HarborRepoItem] = []


class RegistryCreate(BaseModel):
    name: str
    provider: str
    registry_url: str = ""
    namespace: str | None = None
    username: str | None = None
    secret: str
    auth_type: str = Field(default="password", pattern="^(password|aksk)$")
    verify_ssl: bool = True
    description: str | None = None


class RegistryUpdate(BaseModel):
    name: str | None = None
    registry_url: str | None = None
    namespace: str | None = None
    username: str | None = None
    secret: str | None = None
    auth_type: str | None = Field(default=None, pattern="^(password|aksk)$")
    verify_ssl: bool | None = None
    is_active: bool | None = None
    description: str | None = None


class RegistryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    provider: str
    registry_url: str
    namespace: str | None
    username: str | None
    verify_ssl: bool
    is_active: bool
    description: str | None
    created_at: datetime


class RegistryRepoItem(BaseModel):
    registry_id: int
    registry_name: str
    provider: str
    image_repo: str
    registry_url: str


class RegistryReposSearchOut(BaseModel):
    keyword: str
    repositories: list[RegistryRepoItem] = []


class RegistryTagsOut(BaseModel):
    registry_id: int
    image_repo: str
    tags: list[str] = []


class PipelineRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    app_id: int
    app_env_id: int
    image_tag: str
    deploy_type: str = "docker"
    git_ref_type: str | None = None
    build_number: int | None = None
    build_id: str | None = None
    publish_target: str | None = None
    artifact_type: str | None = None
    git_commit_sha: str | None = None
    resolved_image_ref: str | None = None
    artifact_path: str | None = None
    rollback_source_run_id: int | None = None
    status: str
    current_step: str | None
    created_at: datetime
    finished_at: datetime | None
    app_name: str | None = None
    env_name: str | None = None
    image_repo: str | None = None
    git_repo_url: str | None = None
    triggered_by_username: str | None = None
    trigger_source: str = "manual"
    approved_by_username: str | None = None
    approved_at: datetime | None = None
    approval_comment: str | None = None
    elapsed_seconds: int = 0


class PipelineRunDetailOut(PipelineRunOut):
    logs: str | None = None


class PipelineArtifactVersionOut(BaseModel):
    run_id: int
    build_number: int | None = None
    image_tag: str
    deploy_type: str = "docker"
    git_ref_type: str | None = None
    git_commit_sha: str | None = None
    resolved_image_ref: str | None = None
    artifact_type: str | None = None
    artifact_path: str | None = None
    created_at: datetime
    triggered_by_username: str | None = None
    is_latest_success: bool = False


class PipelineRollbackToVersion(BaseModel):
    app_env_id: int
    target_run_id: int


class MessageOut(BaseModel):
    message: str


class APIError(BaseModel):
    detail: str


class JobTemplateCreate(BaseModel):
    name: str
    script: str
    description: str | None = None
    timeout_seconds: int = Field(default=120, ge=10, le=3600)


class JobTemplateUpdate(BaseModel):
    name: str | None = None
    script: str | None = None
    description: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=10, le=3600)


class JobTemplateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    script: str
    description: str | None
    timeout_seconds: int
    created_by: int
    created_at: datetime
    updated_at: datetime


class JobScheduleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=255)
    template_id: int | None = None
    script: str | None = None
    host_ids: list[int] = Field(min_length=1)
    timeout_seconds: int | None = Field(default=None, ge=10, le=3600)
    cron_expression: str = Field(min_length=9, max_length=128)
    timezone: str = Field(default="Asia/Shanghai", max_length=64)
    is_enabled: bool = True


class JobScheduleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=255)
    template_id: int | None = None
    script: str | None = None
    host_ids: list[int] | None = Field(default=None, min_length=1)
    timeout_seconds: int | None = Field(default=None, ge=10, le=3600)
    cron_expression: str | None = Field(default=None, min_length=9, max_length=128)
    timezone: str | None = Field(default=None, max_length=64)
    is_enabled: bool | None = None


class JobScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    template_id: int | None
    script: str
    host_ids: list[int]
    timeout_seconds: int
    cron_expression: str
    timezone: str
    is_enabled: bool
    created_by: int
    last_run_at: datetime | None
    last_run_status: str | None
    last_job_run_id: int | None
    next_run_at: datetime | None
    created_at: datetime
    updated_at: datetime


class JobMarketplaceCategoryOut(BaseModel):
    key: str
    label: str


class JobMarketplaceTemplateOut(BaseModel):
    key: str
    name: str
    category: str
    category_label: str
    description: str
    script: str
    timeout_seconds: int
    tags: list[str] = []


class JobMarketplaceCategoryAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    key: str
    label: str
    sort_order: int
    is_active: bool


class JobMarketplaceCategoryCreate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=64)
    sort_order: int = 0
    is_active: bool = True


class JobMarketplaceCategoryUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=64)
    sort_order: int | None = None
    is_active: bool | None = None


class JobMarketplaceTemplateAdminOut(BaseModel):
    id: int
    key: str
    name: str
    category: str
    category_label: str
    description: str
    script: str
    timeout_seconds: int
    tags: list[str] = []
    sort_order: int
    is_active: bool


class JobMarketplaceTemplateCreate(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    category_key: str = Field(min_length=1, max_length=64)
    description: str = ""
    script: str
    timeout_seconds: int = Field(default=120, ge=10, le=3600)
    tags: list[str] = []
    sort_order: int = 0
    is_active: bool = True


class JobMarketplaceTemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    category_key: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    script: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=10, le=3600)
    tags: list[str] | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class JobRunTrigger(BaseModel):
    name: str | None = None
    template_id: int | None = None
    script: str | None = None
    host_ids: list[int] = Field(min_length=1)
    timeout_seconds: int | None = Field(default=None, ge=10, le=3600)


class JobHostResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    host_id: int
    host_name: str | None = None
    hostname: str | None = None
    status: str
    exit_code: int | None
    output: str | None
    started_at: datetime | None
    finished_at: datetime | None


class JobRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    script: str
    template_id: int | None
    schedule_id: int | None = None
    host_ids: list[int]
    timeout_seconds: int
    status: str
    triggered_by: int
    created_at: datetime
    finished_at: datetime | None


class JobRunDetailOut(JobRunOut):
    results: list[JobHostResultOut] = []


class JobHostOut(BaseModel):
    id: int
    name: str
    hostname: str
    port: int
    host_type: str
    has_credential: bool = False


class RecentPipelineRunOut(BaseModel):
    id: int
    project_id: int
    app_name: str | None = None
    env_name: str | None = None
    image_tag: str
    status: str
    created_at: datetime


class RecentJobRunOut(BaseModel):
    id: int
    name: str
    status: str
    host_count: int
    created_at: datetime


class DashboardTodoOut(BaseModel):
    key: str
    title: str
    count: int
    path: str
    severity: str = "warning"


class DashboardStatsOut(BaseModel):
    project_count: int
    host_count: int
    host_online_count: int = 0
    host_offline_count: int = 0
    host_unknown_count: int = 0
    host_online_rate: float | None = None
    app_count: int
    credential_count: int
    pipeline_running: int
    pipeline_failed_7d: int
    pipeline_success_7d: int
    job_failed_7d: int
    job_success_7d: int
    recent_pipeline_runs: list[RecentPipelineRunOut] = []
    recent_job_runs: list[RecentJobRunOut] = []
    todos: list[DashboardTodoOut] = []
    failed_pipeline_runs: list[RecentPipelineRunOut] = []


class AuditLogOut(BaseModel):
    id: int
    user_id: int | None
    username: str | None = None
    action: str
    action_label: str | None = None
    resource_type: str | None
    resource_id: str | None
    host_id: int | None
    host_name: str | None = None
    detail: dict | None = None
    ip_address: str | None
    created_at: datetime


class AuditLogListOut(BaseModel):
    items: list[AuditLogOut]
    total: int


class AuditActionOut(BaseModel):
    action: str
    label: str


class AuditActionListOut(BaseModel):
    items: list[AuditActionOut]


class DangerousRuleCreate(BaseModel):
    name: str
    pattern: str
    description: str | None = None
    enabled: bool = True
    apply_webssh: bool = True
    apply_job: bool = True


class DangerousRuleUpdate(BaseModel):
    name: str | None = None
    pattern: str | None = None
    description: str | None = None
    enabled: bool | None = None
    apply_webssh: bool | None = None
    apply_job: bool | None = None


class DangerousRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    pattern: str
    description: str | None
    enabled: bool
    apply_webssh: bool
    apply_job: bool
    is_builtin: bool
    created_at: datetime
    updated_at: datetime


class TerminalSessionOut(BaseModel):
    id: int
    user_id: int
    username: str | None = None
    host_id: int
    host_name: str | None = None
    ip_address: str | None = None
    status: str
    started_at: datetime
    ended_at: datetime | None = None
    recording_format: str = "text"
    transcript_size: int = 0
    transcript: str | None = None


class TerminalSessionListOut(BaseModel):
    items: list[TerminalSessionOut]
    total: int


class SftpEntryOut(BaseModel):
    name: str
    path: str
    size: int
    is_dir: bool
    mtime: str | None = None


class SftpListOut(BaseModel):
    path: str
    parent: str | None = None
    entries: list[SftpEntryOut] = []


class SftpMkdir(BaseModel):
    path: str = "/"
    name: str


class SftpRename(BaseModel):
    old_path: str
    new_path: str


class SftpReadOut(BaseModel):
    path: str
    content: str
    size: int


class SftpWrite(BaseModel):
    path: str
    content: str


class SftpUploadInit(BaseModel):
    path: str = "/"
    filename: str = Field(min_length=1, max_length=255)
    total_size: int = Field(gt=0)
    upload_id: str | None = None


class SftpUploadInitOut(BaseModel):
    upload_id: str
    chunk_size: int
    received_bytes: int
    total_size: int
    resumed: bool = False


class SftpUploadChunkOut(BaseModel):
    upload_id: str
    received_bytes: int
    total_size: int


class SftpUploadStatusOut(BaseModel):
    upload_id: str
    filename: str
    received_bytes: int
    total_size: int
    complete: bool


class CloudSyncRequest(BaseModel):
    credential_id: int
    region: str
    node_id: int
    exclude_name_patterns: list[str] = Field(default_factory=list)
    exclude_ip_patterns: list[str] = Field(default_factory=list)


class CloudSyncRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(pattern=r"^(aliyun|tencent)$")
    credential_id: int
    region: str = Field(min_length=1, max_length=64)
    node_id: int
    sync_mode: str = Field(default="manual", pattern=r"^(manual|auto)$")
    is_enabled: bool = True
    exclude_name_patterns: list[str] = Field(default_factory=list)
    exclude_ip_patterns: list[str] = Field(default_factory=list)


class CloudSyncRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    provider: str | None = Field(default=None, pattern=r"^(aliyun|tencent)$")
    credential_id: int | None = None
    region: str | None = Field(default=None, min_length=1, max_length=64)
    node_id: int | None = None
    sync_mode: str | None = Field(default=None, pattern=r"^(manual|auto)$")
    is_enabled: bool | None = None
    exclude_name_patterns: list[str] | None = None
    exclude_ip_patterns: list[str] | None = None


class CloudSyncRuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    name: str
    provider: str
    credential_id: int
    credential_name: str | None = None
    region: str
    node_id: int
    node_name: str | None = None
    sync_mode: str
    is_enabled: bool
    exclude_name_patterns: list[str] = Field(default_factory=list)
    exclude_ip_patterns: list[str] = Field(default_factory=list)
    last_sync_at: datetime | None = None
    last_sync_status: str | None = None
    last_sync_message: str | None = None
    created_at: datetime
    updated_at: datetime


class CmdbSyncResult(BaseModel):
    created: int = 0
    updated: int = 0
    skipped: int = 0
    total_fetched: int = 0
    errors: list[str] = []


class CmdbImportResult(BaseModel):
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[str] = []


class CloudRegionsOut(BaseModel):
    aliyun: list[str]
    tencent: list[str]


class SystemSettingFieldOut(BaseModel):
    key: str
    label: str
    value: str | bool | int | None = None
    raw_empty: bool = True
    source: str = "default"
    type: str = "str"
    options: list[str] | None = None
    secret: bool = False
    masked: bool = False
    restart_required: bool = False
    placeholder: str | None = None
    hint: str | None = None


class SystemSettingGroupOut(BaseModel):
    key: str
    title: str
    fields: list[SystemSettingFieldOut]


class SystemSettingsOut(BaseModel):
    groups: list[SystemSettingGroupOut]


class SystemSettingsUpdate(BaseModel):
    values: dict[str, str | bool | int | None]


class CeleryWorkerStatusOut(BaseModel):
    name: str
    status: str


class CeleryStatusOut(BaseModel):
    enabled: bool
    fallback_local_enabled: bool
    redis_configured: bool
    broker_configured: bool
    broker_reachable: bool
    worker_online: bool
    workers: list[CeleryWorkerStatusOut]
    worker_concurrency: int = 2
    worker_runtime_concurrency: int | None = None
    worker_active_tasks: int = 0
    worker_replicas: int = 1
    worker_process_count: int = 0
    running_container_count: int = 0
    container_count: int = 0
    deploy_diagnostics: dict[str, Any] = {}
    summary: str


class CeleryApplyOut(BaseModel):
    ok: bool
    concurrency: int
    replicas: int
    restarted: int
    worker_containers: int = 0
    running_containers: int = 0
    message: str
    diagnostics: dict[str, Any] = {}


class PlatformBrandingOut(BaseModel):
    name: str
    subtitle: str
    tagline: str
    logo_abbr: str
    logo_url: str | None = None
    timezone: str = "Asia/Shanghai"
    terminal_watermark_enabled: bool = False
    sftp_max_upload_mb: int = 8192
    sftp_max_read_kb: int = 512
    platform_logo_max_mb: int = 2
    http_max_body_mb: int = 64


class EnvDefinitionOut(BaseModel):
    code: str
    label: str
