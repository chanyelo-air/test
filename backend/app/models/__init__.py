import enum
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.credential import validate_kubeconfig

# 注册 cluster 表到元数据（供 Base.metadata.create_all 使用）
from app.models.cluster_node import ClusterNode, ClusterNodeEvent  # noqa: F401


class AuthSource(str, enum.Enum):
    LOCAL = "local"
    LDAP = "ldap"


class HostType(str, enum.Enum):
    DIRECT = "direct"
    JUMP = "jump"
    INTERNAL = "internal"


class GranteeType(str, enum.Enum):
    USER = "user"
    ROLE = "role"


class GrantTargetType(str, enum.Enum):
    PROJECT = "project"
    NODE = "node"
    HOST = "host"
    APP = "app"
    JOB = "job"
    DATABASE = "database"


class AccessRequestStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class SqlChangeRequestStatus(str, enum.Enum):
    PENDING = "pending"
    SCHEDULED = "scheduled"
    EXECUTED = "executed"
    FAILED = "failed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class SqlChangeRiskLevel(str, enum.Enum):
    DML = "dml"
    DELETE = "delete"
    BATCH = "batch"


class CredentialType(str, enum.Enum):
    SSH_KEY = "ssh_key"
    SSH_PASSWORD = "ssh_password"
    CLOUD_AKSK = "cloud_aksk"
    GIT_HTTP = "git_http"
    KUBECONFIG = "kubeconfig"
    DATABASE = "database"
    MYSQL = "mysql"
    POSTGRESQL = "postgresql"
    REDIS = "redis"
    MONGODB = "mongodb"


class CloudSyncMode(str, enum.Enum):
    MANUAL = "manual"
    AUTO = "auto"


class RegistryProvider(str, enum.Enum):
    HARBOR = "harbor"
    ALIYUN = "aliyun"
    TENCENT = "tencent"
    GIT = "git"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(128), unique=True, nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    auth_source: Mapped[AuthSource] = mapped_column(Enum(AuthSource), default=AuthSource.LOCAL)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False)
    token_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    roles: Mapped[list["Role"]] = relationship(secondary="user_roles", back_populates="users")
    project_memberships: Mapped[list["ProjectMember"]] = relationship(back_populates="user")


class Role(Base):
    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    users: Mapped[list[User]] = relationship(secondary="user_roles", back_populates="roles")
    permissions: Mapped[list["Permission"]] = relationship(
        secondary="role_permissions", back_populates="roles"
    )


class Permission(Base):
    __tablename__ = "permissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    module: Mapped[str] = mapped_column(String(64))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)

    roles: Mapped[list[Role]] = relationship(secondary="role_permissions", back_populates="permissions")


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = (UniqueConstraint("user_id", "role_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "permission_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id", ondelete="CASCADE"))
    permission_id: Mapped[int] = mapped_column(ForeignKey("permissions.id", ondelete="CASCADE"))


class CmdbNode(Base):
    __tablename__ = "cmdb_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("cmdb_nodes.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(128))
    path: Mapped[str] = mapped_column(String(1024), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    parent: Mapped["CmdbNode | None"] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list["CmdbNode"]] = relationship(back_populates="parent")
    hosts: Mapped[list["Host"]] = relationship(back_populates="node")


class Host(Base):
    __tablename__ = "hosts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    node_id: Mapped[int] = mapped_column(ForeignKey("cmdb_nodes.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    hostname: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer, default=22)
    host_type: Mapped[HostType] = mapped_column(Enum(HostType), default=HostType.DIRECT)
    jump_host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="SET NULL"), nullable=True)
    credential_id: Mapped[int | None] = mapped_column(
        ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True
    )
    inner_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outer_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_alive: Mapped[bool] = mapped_column(Boolean, default=True)
    last_probed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    node: Mapped[CmdbNode] = relationship(back_populates="hosts")
    jump_host: Mapped["Host | None"] = relationship(remote_side=[id])
    credential: Mapped["Credential | None"] = relationship(back_populates="hosts")


class Credential(Base):
    __tablename__ = "credentials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    cred_type: Mapped[CredentialType] = mapped_column(Enum(CredentialType))
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    encrypted_payload: Mapped[str] = mapped_column(Text)
    encrypted_passphrase: Mapped[str | None] = mapped_column(Text, nullable=True)
    key_version: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    hosts: Mapped[list[Host]] = relationship(back_populates="credential")


class CloudSyncRule(Base):
    __tablename__ = "cloud_sync_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(32))
    credential_id: Mapped[int] = mapped_column(ForeignKey("credentials.id", ondelete="CASCADE"))
    region: Mapped[str] = mapped_column(String(64))
    node_id: Mapped[int] = mapped_column(ForeignKey("cmdb_nodes.id", ondelete="CASCADE"))
    sync_mode: Mapped[CloudSyncMode] = mapped_column(Enum(CloudSyncMode), default=CloudSyncMode.MANUAL)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_sync_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    exclude_name_patterns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    exclude_ip_patterns: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    credential: Mapped["Credential"] = relationship()
    node: Mapped["CmdbNode"] = relationship()


class ImageRegistry(Base):
    __tablename__ = "image_registries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    provider: Mapped[RegistryProvider] = mapped_column(Enum(RegistryProvider))
    registry_url: Mapped[str] = mapped_column(String(512))
    region: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    namespace: Mapped[str | None] = mapped_column(String(128), nullable=True)
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    encrypted_payload: Mapped[str] = mapped_column(Text)
    verify_ssl: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AssetGrant(Base):
    __tablename__ = "asset_grants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    grantee_type: Mapped[GranteeType] = mapped_column(Enum(GranteeType))
    grantee_id: Mapped[int] = mapped_column(Integer, index=True)
    target_type: Mapped[GrantTargetType] = mapped_column(Enum(GrantTargetType))
    target_project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True
    )
    target_node_id: Mapped[int | None] = mapped_column(
        ForeignKey("cmdb_nodes.id", ondelete="CASCADE"), nullable=True
    )
    target_host_id: Mapped[int | None] = mapped_column(
        ForeignKey("hosts.id", ondelete="CASCADE"), nullable=True
    )
    target_app_id: Mapped[int | None] = mapped_column(
        ForeignKey("apps.id", ondelete="CASCADE"), nullable=True
    )
    target_job_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_templates.id", ondelete="CASCADE"), nullable=True
    )
    target_database_id: Mapped[int | None] = mapped_column(
        ForeignKey("database_instances.id", ondelete="CASCADE"), nullable=True
    )
    allow_actions: Mapped[list] = mapped_column(JSON, default=list)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AccessRequest(Base):
    __tablename__ = "access_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    applicant_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(Text)
    status: Mapped[AccessRequestStatus] = mapped_column(
        Enum(AccessRequestStatus), default=AccessRequestStatus.PENDING, index=True
    )
    target_host_ids: Mapped[list] = mapped_column(JSON, default=list)
    target_app_ids: Mapped[list] = mapped_column(JSON, default=list)
    target_database_ids: Mapped[list] = mapped_column(JSON, default=list)
    allow_actions: Mapped[list] = mapped_column(JSON, default=list)
    database_allow_actions: Mapped[list] = mapped_column(JSON, default=list)
    approver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approve_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    grant_duration: Mapped[str | None] = mapped_column(String(16), nullable=True)
    grant_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    grant_ids: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    applicant: Mapped["User"] = relationship(foreign_keys=[applicant_id])
    approver: Mapped["User | None"] = relationship(foreign_keys=[approver_id])
    project: Mapped["Project"] = relationship()


class SqlChangeRequest(Base):
    __tablename__ = "sql_change_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    applicant_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    instance_id: Mapped[int] = mapped_column(ForeignKey("database_instances.id", ondelete="CASCADE"), index=True)
    batch_instance_ids: Mapped[list] = mapped_column(JSON, default=list)
    db_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sql_text: Mapped[str] = mapped_column(Text)
    rollback_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str] = mapped_column(Text)
    risk_level: Mapped[SqlChangeRiskLevel] = mapped_column(
        Enum(SqlChangeRiskLevel), default=SqlChangeRiskLevel.DML, index=True
    )
    status: Mapped[SqlChangeRequestStatus] = mapped_column(
        Enum(SqlChangeRequestStatus), default=SqlChangeRequestStatus.PENDING, index=True
    )
    source: Mapped[str] = mapped_column(String(32), default="ticket_page")
    preview_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    execution_result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    execute_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    approver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approve_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    delete_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    applicant: Mapped["User"] = relationship(foreign_keys=[applicant_id])
    approver: Mapped["User | None"] = relationship(foreign_keys=[approver_id])
    project: Mapped["Project"] = relationship()
    instance: Mapped["DatabaseInstance"] = relationship()


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    approval_webhook_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    approval_webhook_type: Mapped[str | None] = mapped_column(String(32), nullable=True, default="auto")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    members: Mapped[list["ProjectMember"]] = relationship(back_populates="project")
    apps: Mapped[list["App"]] = relationship(back_populates="project")


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(32), default="member")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    project: Mapped[Project] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="project_memberships")


class App(Base):
    __tablename__ = "apps"
    __table_args__ = (UniqueConstraint("project_id", "name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    project: Mapped[Project] = relationship(back_populates="apps")
    envs: Mapped[list["AppEnv"]] = relationship(
        back_populates="app",
        cascade="all, delete-orphan",
    )


class K8sStrategy(str, enum.Enum):
    ROLLING = "rolling"
    BLUE_GREEN = "blue_green"
    CANARY = "canary"


class AppEnv(Base):
    __tablename__ = "app_envs"
    __table_args__ = (UniqueConstraint("app_id", "env_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"))
    env_name: Mapped[str] = mapped_column(String(32))
    registry_id: Mapped[int | None] = mapped_column(
        ForeignKey("image_registries.id", ondelete="SET NULL"), nullable=True
    )
    image_repo: Mapped[str | None] = mapped_column(String(255), nullable=True)
    container_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    health_check_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    port_mappings: Mapped[str | None] = mapped_column(String(512), nullable=True)
    network_mode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    container_args: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    env_vars: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    volumes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    deploy_type: Mapped[str] = mapped_column(String(16), default="docker")
    git_repo_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    git_registry_id: Mapped[int | None] = mapped_column(
        ForeignKey("image_registries.id", ondelete="SET NULL"), nullable=True
    )
    git_workdir: Mapped[str | None] = mapped_column(String(512), nullable=True)
    git_ref_mode: Mapped[str] = mapped_column(String(16), default="both")
    git_ref_filter: Mapped[str | None] = mapped_column(String(512), nullable=True)
    image_tag_filter: Mapped[str | None] = mapped_column(String(512), nullable=True)
    build_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    build_language_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    auto_install_runtime: Mapped[bool] = mapped_column(Boolean, default=True)
    build_container_image: Mapped[str | None] = mapped_column(String(256), nullable=True)
    build_script: Mapped[str | None] = mapped_column(Text, nullable=True)
    publish_target: Mapped[str] = mapped_column(String(16), default="remote")
    publish_mode: Mapped[str] = mapped_column(String(16), default="auto")
    approval_required: Mapped[bool] = mapped_column(Boolean, default=False)
    deploy_online_hosts_only: Mapped[bool] = mapped_column(Boolean, default=False)
    binary_artifact_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    deploy_script: Mapped[str | None] = mapped_column(Text, nullable=True)
    git_webhook_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    git_webhook_token: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    git_webhook_secret: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # k8s deployment fields
    kubeconfig_id: Mapped[int | None] = mapped_column(
        ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True
    )
    kubeconfig_context: Mapped[str | None] = mapped_column(String(128), nullable=True)
    k8s_namespace: Mapped[str | None] = mapped_column(String(128), nullable=True)
    k8s_service_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    k8s_service_type: Mapped[str | None] = mapped_column(String(32), nullable=True, default="ClusterIP")
    k8s_service_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    k8s_replicas: Mapped[int] = mapped_column(Integer, default=1)
    k8s_strategy: Mapped[str] = mapped_column(String(16), default="rolling")
    k8s_canary_weight: Mapped[int | None] = mapped_column(Integer, nullable=True)
    k8s_health_check_path: Mapped[str | None] = mapped_column(String(256), nullable=True)
    k8s_readiness_probe_delay: Mapped[int | None] = mapped_column(Integer, nullable=True)
    k8s_configmap_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    k8s_configmap_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    k8s_pvc_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    k8s_pvc_size: Mapped[str | None] = mapped_column(String(32), nullable=True)
    k8s_pvc_storage_class: Mapped[str | None] = mapped_column(String(128), nullable=True)
    k8s_volume_mount_path: Mapped[str | None] = mapped_column(String(256), nullable=True)
    image_pull_secret_name: Mapped[str | None] = mapped_column(String(128), nullable=True)

    # relationships
    app: Mapped[App] = relationship(back_populates="envs")
    hosts: Mapped[list["AppEnvHost"]] = relationship(
        back_populates="app_env",
        cascade="all, delete-orphan",
    )
    nodes: Mapped[list["AppEnvNode"]] = relationship(
        back_populates="app_env",
        cascade="all, delete-orphan",
    )


class AppEnvHost(Base):
    __tablename__ = "app_env_hosts"
    __table_args__ = (UniqueConstraint("app_env_id", "host_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_env_id: Mapped[int] = mapped_column(ForeignKey("app_envs.id", ondelete="CASCADE"))
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"))
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    app_env: Mapped[AppEnv] = relationship(back_populates="hosts")
    host: Mapped[Host] = relationship()


class AppEnvNode(Base):
    __tablename__ = "app_env_nodes"
    __table_args__ = (UniqueConstraint("app_env_id", "node_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_env_id: Mapped[int] = mapped_column(ForeignKey("app_envs.id", ondelete="CASCADE"))
    node_id: Mapped[int] = mapped_column(ForeignKey("cmdb_nodes.id", ondelete="CASCADE"))
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    app_env: Mapped[AppEnv] = relationship(back_populates="nodes")
    node: Mapped[CmdbNode] = relationship()


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("apps.id", ondelete="CASCADE"), index=True)
    app_env_id: Mapped[int] = mapped_column(ForeignKey("app_envs.id", ondelete="CASCADE"))
    image_tag: Mapped[str] = mapped_column(String(128))
    deploy_type: Mapped[str] = mapped_column(String(16), default="docker")
    git_ref_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    build_number: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    build_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    publish_target: Mapped[str | None] = mapped_column(String(16), nullable=True)
    artifact_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    git_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trigger_source: Mapped[str] = mapped_column(String(16), default="manual")
    resolved_image_ref: Mapped[str | None] = mapped_column(String(512), nullable=True)
    artifact_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    rollback_source_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("pipeline_runs.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="pending")
    current_step: Mapped[str | None] = mapped_column(String(32), nullable=True)
    triggered_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approval_comment: Mapped[str | None] = mapped_column(String(512), nullable=True)
    approval_code_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    approval_code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    online_hosts_only: Mapped[bool] = mapped_column(Boolean, default=False)
    logs: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    action: Mapped[str] = mapped_column(String(128))
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    host_id: Mapped[int | None] = mapped_column(ForeignKey("hosts.id", ondelete="SET NULL"), nullable=True)
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class JobTemplate(Base):
    __tablename__ = "job_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    script: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class JobMarketplaceCategory(Base):
    __tablename__ = "job_marketplace_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    label: Mapped[str] = mapped_column(String(64))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    templates: Mapped[list["JobMarketplaceTemplate"]] = relationship(
        back_populates="category", cascade="all, delete-orphan"
    )


class JobMarketplaceTemplate(Base):
    __tablename__ = "job_marketplace_templates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128))
    category_id: Mapped[int] = mapped_column(
        ForeignKey("job_marketplace_categories.id", ondelete="RESTRICT"), index=True
    )
    description: Mapped[str] = mapped_column(String(512), default="")
    script: Mapped[str] = mapped_column(Text)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    tags: Mapped[list] = mapped_column(JSON, default=list)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    category: Mapped[JobMarketplaceCategory] = relationship(back_populates="templates")


class JobSchedule(Base):
    __tablename__ = "job_schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    template_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_templates.id", ondelete="SET NULL"), nullable=True
    )
    script: Mapped[str] = mapped_column(Text)
    host_ids: Mapped[list] = mapped_column(JSON, default=list)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    cron_expression: Mapped[str] = mapped_column(String(128))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_run_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    last_job_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_runs.id", ondelete="SET NULL"), nullable=True
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class JobRun(Base):
    __tablename__ = "job_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(128))
    script: Mapped[str] = mapped_column(Text)
    template_id: Mapped[int | None] = mapped_column(ForeignKey("job_templates.id", ondelete="SET NULL"), nullable=True)
    schedule_id: Mapped[int | None] = mapped_column(
        ForeignKey("job_schedules.id", ondelete="SET NULL"), nullable=True, index=True
    )
    host_ids: Mapped[list] = mapped_column(JSON, default=list)
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    triggered_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    results: Mapped[list["JobHostResult"]] = relationship(back_populates="job_run", cascade="all, delete-orphan")


class JobHostResult(Base):
    __tablename__ = "job_host_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_run_id: Mapped[int] = mapped_column(ForeignKey("job_runs.id", ondelete="CASCADE"), index=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    exit_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    job_run: Mapped[JobRun] = relationship(back_populates="results")
    host: Mapped[Host] = relationship()


class DangerousCommandRule(Base):
    __tablename__ = "dangerous_command_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    pattern: Mapped[str] = mapped_column(String(512))
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    apply_webssh: Mapped[bool] = mapped_column(Boolean, default=True)
    apply_job: Mapped[bool] = mapped_column(Boolean, default=True)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TerminalSessionRecord(Base):
    __tablename__ = "terminal_session_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("hosts.id", ondelete="CASCADE"), index=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active")
    recording_format: Mapped[str] = mapped_column(String(16), default="asciicast")
    transcript: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    host: Mapped[Host] = relationship()


class NotificationType(str, enum.Enum):
    PIPELINE_SUCCESS = "pipeline_success"
    PIPELINE_FAILED = "pipeline_failed"
    TICKET_APPROVED = "ticket_approved"
    TICKET_REJECTED = "ticket_rejected"
    TICKET_PENDING_APPROVAL = "ticket_pending_approval"
    SQL_TICKET_PENDING = "sql_ticket_pending"
    SQL_TICKET_EXECUTED = "sql_ticket_executed"
    SQL_TICKET_FAILED = "sql_ticket_failed"
    SQL_TICKET_REJECTED = "sql_ticket_rejected"


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    type: Mapped[NotificationType] = mapped_column(
        Enum(NotificationType), default=NotificationType.PIPELINE_SUCCESS, index=True
    )
    title: Mapped[str] = mapped_column(String(256))
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    resource_type: Mapped[str] = mapped_column(String(32))
    resource_id: Mapped[int] = mapped_column(Integer)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )

    user: Mapped["User"] = relationship(foreign_keys=[user_id])


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class DatabaseGroup(Base):
    __tablename__ = "database_groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    project_id: Mapped[int] = mapped_column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    parent_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("database_groups.id", ondelete="CASCADE"), nullable=True)
    name: Mapped[str] = mapped_column(String(128))
    path: Mapped[str] = mapped_column(String(1024), index=True)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    parent: Mapped["DatabaseGroup | None"] = relationship(remote_side=[id], back_populates="children")
    children: Mapped[list["DatabaseGroup"]] = relationship(back_populates="parent")
    instances: Mapped[list["DatabaseInstance"]] = relationship(back_populates="group")


class DatabaseInstance(Base):
    __tablename__ = "database_instances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    db_type: Mapped[str] = mapped_column(String(32))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    db_name: Mapped[str] = mapped_column(String(128), default="")
    credential_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("credentials.id", ondelete="SET NULL"), nullable=True)
    group_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("database_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    extra_params: Mapped[dict] = mapped_column(JSON, default=dict)
    project_id: Mapped[int] = mapped_column(Integer, ForeignKey("projects.id", ondelete="CASCADE"))
    is_alive: Mapped[bool] = mapped_column(Boolean, default=False)
    last_probed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    group: Mapped["DatabaseGroup | None"] = relationship(back_populates="instances")


class DeploymentRecord(Base):
    __tablename__ = "deployment_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_name: Mapped[str] = mapped_column(String(128))
    stack_name: Mapped[str] = mapped_column(String(128))
    compose_file: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_tag: Mapped[str | None] = mapped_column(String(256), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending")
    triggered_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    log_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
