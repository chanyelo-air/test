import logging

from sqlalchemy import inspect, text

from app.core.database import engine

logger = logging.getLogger(__name__)


def _drop_column_if_exists(table: str, column: str) -> None:
    inspector = inspect(engine)
    if not inspector.has_table(table):
        return
    columns = {col["name"] for col in inspector.get_columns(table)}
    if column not in columns:
        return
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "postgresql":
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}"))
        else:
            conn.execute(text(f"ALTER TABLE {table} DROP COLUMN {column}"))


def _rebuild_sqlite_apps_without_approval_required() -> None:
    """SQLite 旧版本不支持 DROP COLUMN 时，重建 apps 表去掉 approval_required。"""
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys=OFF"))
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS apps_new (
                    id INTEGER PRIMARY KEY,
                    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    name VARCHAR(128) NOT NULL,
                    description VARCHAR(255),
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (project_id, name)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO apps_new (id, project_id, name, description, created_at)
                SELECT id, project_id, name, description, created_at FROM apps
                """
            )
        )
        conn.execute(text("DROP TABLE apps"))
        conn.execute(text("ALTER TABLE apps_new RENAME TO apps"))
        conn.execute(text("PRAGMA foreign_keys=ON"))


def _drop_apps_legacy_approval_required() -> None:
    """发布审批已迁至 app_envs，删除 apps 表遗留的 approval_required 列。"""
    inspector = inspect(engine)
    if not inspector.has_table("apps"):
        return
    columns = {col["name"] for col in inspector.get_columns("apps")}
    if "approval_required" not in columns:
        return
    try:
        _drop_column_if_exists("apps", "approval_required")
        logger.info("已移除 apps.approval_required 遗留列")
    except Exception as exc:
        logger.warning("DROP COLUMN 失败，尝试重建 apps 表: %s", exc)
        if engine.dialect.name == "sqlite":
            try:
                _rebuild_sqlite_apps_without_approval_required()
                logger.info("已通过重建表移除 apps.approval_required")
            except Exception as exc2:
                logger.exception("重建 apps 表失败: %s", exc2)
                raise
        else:
            raise


def run_light_migrations() -> None:
    """轻量迁移：为已有 SQLite/开发库补充新增列。"""
    inspector = inspect(engine)
    if inspector.has_table("users"):
        columns = {col["name"] for col in inspector.get_columns("users")}
        if "token_version" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1"))
    if inspector.has_table("credentials"):
        columns = {col["name"] for col in inspector.get_columns("credentials")}
        if "encrypted_passphrase" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE credentials ADD COLUMN encrypted_passphrase TEXT"))
    if inspector.has_table("hosts"):
        columns = {col["name"] for col in inspector.get_columns("hosts")}
        if "last_probed_at" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE hosts ADD COLUMN last_probed_at DATETIME"))
    if inspector.has_table("app_envs"):
        columns = {col["name"] for col in inspector.get_columns("app_envs")}
        if "registry_id" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE app_envs ADD COLUMN registry_id INTEGER"))
        columns = {col["name"] for col in inspector.get_columns("app_envs")}
        for col_name, col_type in (
            ("port_mappings", "TEXT"),
            ("network_mode", "VARCHAR(64)"),
            ("container_args", "TEXT"),
            ("deploy_type", "VARCHAR(16) DEFAULT 'docker'"),
            ("git_repo_url", "TEXT"),
            ("git_credential_id", "INTEGER"),
            ("git_workdir", "TEXT"),
            ("deploy_script", "TEXT"),
            ("git_ref_mode", "VARCHAR(16) DEFAULT 'both'"),
            ("build_language", "VARCHAR(32)"),
            ("build_language_version", "VARCHAR(32)"),
            ("auto_install_runtime", "BOOLEAN DEFAULT 1"),
            ("build_script", "TEXT"),
            ("build_container_image", "VARCHAR(256)"),
            ("publish_target", "VARCHAR(16) DEFAULT 'remote'"),
            ("publish_mode", "VARCHAR(16) DEFAULT 'auto'"),
            ("binary_artifact_path", "TEXT"),
            ("approval_required", "BOOLEAN DEFAULT 0"),
            ("deploy_online_hosts_only", "BOOLEAN DEFAULT 0"),
            ("git_ref_filter", "TEXT"),
            ("image_tag_filter", "TEXT"),
            ("git_registry_id", "INTEGER"),
            ("env_vars", "JSON"),
            ("volumes", "JSON"),
            ("kubeconfig_id", "INTEGER"),
            ("kubeconfig_context", "VARCHAR(128)"),
            ("k8s_namespace", "VARCHAR(128)"),
            ("k8s_service_enabled", "BOOLEAN DEFAULT 0"),
            ("k8s_service_type", "VARCHAR(32) DEFAULT 'ClusterIP'"),
            ("k8s_service_port", "INTEGER"),
            ("k8s_replicas", "INTEGER DEFAULT 1"),
            ("k8s_strategy", "VARCHAR(16) DEFAULT 'rolling'"),
            ("k8s_canary_weight", "INTEGER"),
            ("k8s_health_check_path", "VARCHAR(256)"),
            ("k8s_readiness_probe_delay", "INTEGER"),
            ("k8s_configmap_enabled", "BOOLEAN DEFAULT 0"),
            ("k8s_configmap_data", "JSON"),
            ("k8s_pvc_enabled", "BOOLEAN DEFAULT 0"),
            ("k8s_pvc_size", "VARCHAR(32)"),
            ("k8s_pvc_storage_class", "VARCHAR(128)"),
            ("k8s_volume_mount_path", "VARCHAR(256)"),
            ("image_pull_secret_name", "VARCHAR(128)"),
            ("helm_registry_id", "INTEGER"),
            ("git_webhook_enabled", "BOOLEAN DEFAULT 0"),
            ("git_webhook_token", "VARCHAR(64)"),
            ("git_webhook_secret", "VARCHAR(512)"),
        ):
            if col_name not in columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE app_envs ADD COLUMN {col_name} {col_type}"))
        columns = {col["name"] for col in inspector.get_columns("app_envs")}
        if "approval_required" in columns and inspector.has_table("apps"):
            app_columns = {col["name"] for col in inspector.get_columns("apps")}
            if "approval_required" in app_columns:
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            """
                            UPDATE app_envs
                            SET approval_required = 1
                            WHERE app_id IN (
                                SELECT id FROM apps WHERE approval_required = 1
                            )
                            AND (approval_required IS NULL OR approval_required = 0)
                            """
                        )
                    )
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE app_envs
                    SET build_language = 'none',
                        build_language_version = NULL,
                        auto_install_runtime = 0
                    WHERE deploy_type = 'git'
                      AND (
                        build_language IS NULL
                        OR build_language = ''
                        OR build_language != 'none'
                        OR auto_install_runtime = 1
                      )
                    """
                )
            )
    if not inspector.has_table("app_env_nodes"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS app_env_nodes (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        app_env_id INTEGER NOT NULL REFERENCES app_envs(id) ON DELETE CASCADE,
                        node_id INTEGER NOT NULL REFERENCES cmdb_nodes(id) ON DELETE CASCADE,
                        UNIQUE (app_env_id, node_id)
                    )
                    """
                )
            )
    if inspector.has_table("app_env_hosts"):
        columns = {col["name"] for col in inspector.get_columns("app_env_hosts")}
        if "config" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE app_env_hosts ADD COLUMN config JSON"))
    if inspector.has_table("app_env_nodes"):
        columns = {col["name"] for col in inspector.get_columns("app_env_nodes")}
        if "config" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE app_env_nodes ADD COLUMN config JSON"))
    if inspector.has_table("pipeline_runs"):
        columns = {col["name"] for col in inspector.get_columns("pipeline_runs")}
        for col_name, col_type in (
            ("approved_by", "INTEGER"),
            ("approved_at", "DATETIME"),
            ("approval_comment", "TEXT"),
            ("approval_code_hash", "TEXT"),
            ("approval_code_expires_at", "DATETIME"),
            ("deploy_type", "VARCHAR(16) DEFAULT 'docker'"),
            ("git_ref_type", "VARCHAR(16)"),
            ("build_id", "VARCHAR(64)"),
            ("build_number", "INTEGER"),
            ("publish_target", "VARCHAR(16)"),
            ("artifact_type", "VARCHAR(16)"),
            ("git_commit_sha", "VARCHAR(64)"),
            ("resolved_image_ref", "VARCHAR(512)"),
            ("artifact_path", "VARCHAR(512)"),
            ("rollback_source_run_id", "INTEGER"),
            ("online_hosts_only", "BOOLEAN DEFAULT 0"),
            ("trigger_source", "VARCHAR(16) DEFAULT 'manual'"),
        ):
            if col_name not in columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE pipeline_runs ADD COLUMN {col_name} {col_type}"))
        columns = {col["name"] for col in inspector.get_columns("pipeline_runs")}
        if "build_number" in columns:
            with engine.begin() as conn:
                env_rows = conn.execute(text("SELECT DISTINCT app_env_id FROM pipeline_runs")).fetchall()
                for (env_id,) in env_rows:
                    run_rows = conn.execute(
                        text(
                            "SELECT id, deploy_type FROM pipeline_runs "
                            "WHERE app_env_id = :env_id ORDER BY id ASC"
                        ),
                        {"env_id": env_id},
                    ).fetchall()
                    for idx, (run_id, deploy_type) in enumerate(run_rows, start=1):
                        conn.execute(
                            text(
                                "UPDATE pipeline_runs SET build_number = :num, "
                                "build_id = CASE WHEN deploy_type = 'git' THEN :bid ELSE build_id END "
                                "WHERE id = :run_id AND build_number IS NULL"
                            ),
                            {"num": idx, "bid": str(idx), "run_id": run_id},
                        )
    if inspector.has_table("projects"):
        columns = {col["name"] for col in inspector.get_columns("projects")}
        if "approval_webhook_url" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE projects ADD COLUMN approval_webhook_url TEXT"))
            columns.add("approval_webhook_url")
        if "approval_webhook_type" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE projects ADD COLUMN approval_webhook_type VARCHAR(32) DEFAULT 'auto'"))
    if not inspector.has_table("system_settings"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS system_settings (
                        key VARCHAR(128) PRIMARY KEY,
                        value TEXT,
                        is_secret BOOLEAN DEFAULT 0,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
    _drop_apps_legacy_approval_required()

    default_project_id = None
    if inspector.has_table("projects"):
        with engine.begin() as conn:
            row = conn.execute(text("SELECT id FROM projects WHERE code = 'default' LIMIT 1")).fetchone()
            if row:
                default_project_id = row[0]
            else:
                row = conn.execute(text("SELECT id FROM projects ORDER BY id ASC LIMIT 1")).fetchone()
                if row:
                    default_project_id = row[0]

    if default_project_id is not None:
        for table in (
            "cmdb_nodes",
            "hosts",
            "credentials",
            "image_registries",
            "job_templates",
            "job_schedules",
            "job_runs",
        ):
            if inspector.has_table(table):
                columns = {col["name"] for col in inspector.get_columns(table)}
                if "project_id" not in columns:
                    with engine.begin() as conn:
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN project_id INTEGER"))
                    columns.add("project_id")
                with engine.begin() as conn:
                    conn.execute(
                        text(f"UPDATE {table} SET project_id = :pid WHERE project_id IS NULL"),
                        {"pid": default_project_id},
                    )

    if inspector.has_table("terminal_session_records"):
        columns = {col["name"] for col in inspector.get_columns("terminal_session_records")}
        if "recording_format" not in columns:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE terminal_session_records ADD COLUMN recording_format VARCHAR(16) DEFAULT 'text'"
                    )
                )
                conn.execute(
                    text(
                        "UPDATE terminal_session_records SET recording_format = 'text' WHERE recording_format IS NULL"
                    )
                )
    if inspector.has_table("asset_grants"):
        columns = {col["name"] for col in inspector.get_columns("asset_grants")}
        for col_name, col_type in (
            ("target_project_id", "INTEGER"),
            ("target_app_id", "INTEGER"),
            ("target_job_id", "INTEGER"),
        ):
            if col_name not in columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE asset_grants ADD COLUMN {col_name} {col_type}"))
        if "expires_at" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE asset_grants ADD COLUMN expires_at DATETIME"))

    if inspector.has_table("access_requests"):
        ar_columns = {col["name"] for col in inspector.get_columns("access_requests")}
        for col_name, col_type in (
            ("grant_duration", "VARCHAR(16)"),
            ("grant_expires_at", "DATETIME"),
            ("target_database_ids", "JSON"),
            ("database_allow_actions", "JSON"),
        ):
            if col_name not in ar_columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE access_requests ADD COLUMN {col_name} {col_type}"))

    if not inspector.has_table("job_marketplace_categories"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS job_marketplace_categories (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        key VARCHAR(64) NOT NULL UNIQUE,
                        label VARCHAR(64) NOT NULL,
                        sort_order INTEGER DEFAULT 0,
                        is_active BOOLEAN DEFAULT 1,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
    if not inspector.has_table("job_marketplace_templates"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS job_marketplace_templates (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        key VARCHAR(64) NOT NULL UNIQUE,
                        name VARCHAR(128) NOT NULL,
                        category_id INTEGER NOT NULL REFERENCES job_marketplace_categories(id),
                        description VARCHAR(512) DEFAULT '',
                        script TEXT NOT NULL,
                        timeout_seconds INTEGER DEFAULT 120,
                        tags TEXT DEFAULT '[]',
                        sort_order INTEGER DEFAULT 0,
                        is_active BOOLEAN DEFAULT 1,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
    if not inspector.has_table("job_schedules"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS job_schedules (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        name VARCHAR(128) NOT NULL,
                        description VARCHAR(255),
                        template_id INTEGER REFERENCES job_templates(id) ON DELETE SET NULL,
                        script TEXT NOT NULL,
                        host_ids TEXT DEFAULT '[]',
                        timeout_seconds INTEGER DEFAULT 120,
                        cron_expression VARCHAR(128) NOT NULL,
                        timezone VARCHAR(64) DEFAULT 'Asia/Shanghai',
                        is_enabled BOOLEAN DEFAULT 1,
                        created_by INTEGER NOT NULL REFERENCES users(id),
                        last_run_at DATETIME,
                        last_run_status VARCHAR(32),
                        last_job_run_id INTEGER REFERENCES job_runs(id) ON DELETE SET NULL,
                        next_run_at DATETIME,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
    if inspector.has_table("job_runs"):
        columns = {col["name"] for col in inspector.get_columns("job_runs")}
        if "schedule_id" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE job_runs ADD COLUMN schedule_id INTEGER"))
        if inspector.has_table("job_schedules"):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE job_runs
                        SET schedule_id = (
                            SELECT id FROM job_schedules WHERE last_job_run_id = job_runs.id LIMIT 1
                        )
                        WHERE schedule_id IS NULL
                          AND id IN (SELECT last_job_run_id FROM job_schedules WHERE last_job_run_id IS NOT NULL)
                        """
                    )
                )

    if not inspector.has_table("cloud_sync_rules"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS cloud_sync_rules (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        name VARCHAR(128) NOT NULL,
                        provider VARCHAR(32) NOT NULL,
                        credential_id INTEGER NOT NULL REFERENCES credentials(id) ON DELETE CASCADE,
                        region VARCHAR(64) NOT NULL,
                        node_id INTEGER NOT NULL REFERENCES cmdb_nodes(id) ON DELETE CASCADE,
                        sync_mode VARCHAR(16) NOT NULL DEFAULT 'manual',
                        is_enabled BOOLEAN DEFAULT 1,
                        last_sync_at DATETIME,
                        last_sync_status VARCHAR(32),
                        last_sync_message VARCHAR(512),
                        exclude_name_patterns JSON,
                        exclude_ip_patterns JSON,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )

    if inspector.has_table("cloud_sync_rules"):
        columns = {col["name"] for col in inspector.get_columns("cloud_sync_rules")}
        if "exclude_name_patterns" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE cloud_sync_rules ADD COLUMN exclude_name_patterns JSON"))
        columns = {col["name"] for col in inspector.get_columns("cloud_sync_rules")}
        if "exclude_ip_patterns" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE cloud_sync_rules ADD COLUMN exclude_ip_patterns JSON"))

    if inspector.has_table("system_settings"):
        from app.core.database import SessionLocal
        from app.services.system_settings_service import migrate_plaintext_infra_secrets

        db = SessionLocal()
        try:
            migrate_plaintext_infra_secrets(db)
        finally:
            db.close()

    from app.core.database import SessionLocal
    from app.services.job_template_marketplace import ensure_marketplace_defaults

    db = SessionLocal()
    try:
        if ensure_marketplace_defaults(db):
            db.commit()
    finally:
        db.close()

    _migrate_git_credentials_to_registries()
    if inspector.has_table("app_envs"):
        pass

    if not inspector.has_table("access_requests"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS access_requests (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        applicant_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        reason TEXT NOT NULL,
                        status VARCHAR(32) NOT NULL DEFAULT 'pending',
                        target_host_ids JSON NOT NULL DEFAULT '[]',
                        target_app_ids JSON NOT NULL DEFAULT '[]',
                        allow_actions JSON NOT NULL DEFAULT '[]',
                        approver_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        approve_comment TEXT,
                        grant_ids JSON NOT NULL DEFAULT '[]',
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        resolved_at DATETIME
                    )
                    """
                )
            )

    if not inspector.has_table("notifications"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS notifications (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        type VARCHAR(32) NOT NULL,
                        title VARCHAR(256) NOT NULL,
                        content TEXT,
                        resource_type VARCHAR(32) NOT NULL,
                        resource_id INTEGER NOT NULL,
                        is_read BOOLEAN DEFAULT 0,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notifications_user_id ON notifications(user_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notifications_is_read ON notifications(is_read)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_notifications_created_at ON notifications(created_at)"))

    if not inspector.has_table("database_instances"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS database_instances (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name VARCHAR(128) NOT NULL,
                        db_type VARCHAR(32) NOT NULL,
                        host VARCHAR(255) NOT NULL,
                        port INTEGER NOT NULL,
                        db_name VARCHAR(128) NOT NULL DEFAULT '',
                        credential_id INTEGER REFERENCES credentials(id) ON DELETE SET NULL,
                        extra_params JSON NOT NULL DEFAULT '{}',
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        is_alive BOOLEAN DEFAULT 0,
                        last_probed_at DATETIME,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_database_instances_project_id ON database_instances(project_id)"))

    # 为 asset_grants 添加 target_database_id 列（幂等）
    col_names = {c["name"] for c in inspector.get_columns("asset_grants")}
    if "target_database_id" not in col_names:
        with engine.begin() as conn:
            dialect = engine.dialect.name
            if dialect == "postgresql":
                conn.execute(text("ALTER TABLE asset_grants ADD COLUMN target_database_id INTEGER REFERENCES database_instances(id) ON DELETE CASCADE"))
            else:
                conn.execute(text("ALTER TABLE asset_grants ADD COLUMN target_database_id INTEGER REFERENCES database_instances(id) ON DELETE CASCADE"))

    if not inspector.has_table("database_groups"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS database_groups (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        parent_id INTEGER REFERENCES database_groups(id) ON DELETE CASCADE,
                        name VARCHAR(128) NOT NULL,
                        path VARCHAR(1024) NOT NULL,
                        description VARCHAR(255),
                        sort_order INTEGER DEFAULT 0,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_database_groups_project_id ON database_groups(project_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_database_groups_path ON database_groups(path)"))

    if inspector.has_table("database_instances"):
        inst_cols = {c["name"] for c in inspector.get_columns("database_instances")}
        if "group_id" not in inst_cols:
            with engine.begin() as conn:
                dialect = engine.dialect.name
                if dialect == "postgresql":
                    conn.execute(text(
                        "ALTER TABLE database_instances ADD COLUMN group_id INTEGER "
                        "REFERENCES database_groups(id) ON DELETE SET NULL"
                    ))
                else:
                    conn.execute(text(
                        "ALTER TABLE database_instances ADD COLUMN group_id INTEGER "
                        "REFERENCES database_groups(id) ON DELETE SET NULL"
                    ))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_database_instances_group_id ON database_instances(group_id)"))

    if not inspector.has_table("sql_change_requests"):
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE IF NOT EXISTS sql_change_requests (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        applicant_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                        project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                        instance_id INTEGER NOT NULL REFERENCES database_instances(id) ON DELETE CASCADE,
                        batch_instance_ids JSON NOT NULL DEFAULT '[]',
                        db_name VARCHAR(128),
                        sql_text TEXT NOT NULL,
                        rollback_sql TEXT,
                        reason TEXT NOT NULL,
                        risk_level VARCHAR(32) NOT NULL DEFAULT 'dml',
                        status VARCHAR(32) NOT NULL DEFAULT 'pending',
                        source VARCHAR(32) NOT NULL DEFAULT 'ticket_page',
                        preview_result JSON,
                        execution_result JSON,
                        execute_at DATETIME,
                        approver_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                        approve_comment TEXT,
                        delete_confirmed BOOLEAN DEFAULT 0,
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        resolved_at DATETIME,
                        executed_at DATETIME
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_sql_change_requests_applicant_id ON sql_change_requests(applicant_id)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_sql_change_requests_status ON sql_change_requests(status)"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_sql_change_requests_execute_at ON sql_change_requests(execute_at)"))

    _sync_permission_catalog_on_migrate()


def _sync_permission_catalog_on_migrate() -> None:
    """启动时同步权限目录，并为 admin 角色补齐新权限。"""
    from app.core.database import SessionLocal
    from app.models import Permission, Role, RolePermission
    from app.scripts.seed import sync_permission_catalog

    db = SessionLocal()
    try:
        sync_permission_catalog(db)
        admin_role = db.query(Role).filter(Role.name == "admin").first()
        if admin_role:
            for perm in db.query(Permission).all():
                exists = (
                    db.query(RolePermission)
                    .filter(RolePermission.role_id == admin_role.id, RolePermission.permission_id == perm.id)
                    .first()
                )
                if not exists:
                    db.add(RolePermission(role_id=admin_role.id, permission_id=perm.id))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("permission catalog sync failed")
    finally:
        db.close()


def _migrate_git_credentials_to_registries() -> None:
    """将凭证管理中的 Git 账号密码迁移到仓库密钥，并更新任务绑定。"""
    import json

    from app.core.crypto import decrypt_secret, encrypt_secret
    from app.core.database import SessionLocal
    from app.models import Credential, CredentialType, ImageRegistry, RegistryProvider

    inspector = inspect(engine)
    if not inspector.has_table("app_envs") or not inspector.has_table("credentials"):
        return

    db = SessionLocal()
    try:
        cred_to_reg: dict[int, int] = {}
        creds = db.query(Credential).filter(Credential.cred_type == CredentialType.GIT_HTTP).all()
        for cred in creds:
            existing = (
                db.query(ImageRegistry)
                .filter(
                    ImageRegistry.project_id == cred.project_id,
                    ImageRegistry.name == cred.name,
                    ImageRegistry.provider == RegistryProvider.GIT,
                )
                .first()
            )
            if existing:
                cred_to_reg[cred.id] = existing.id
                continue
            try:
                password = decrypt_secret(cred.encrypted_payload)
            except Exception:
                logger.warning("skip git credential migration for cred id=%s", cred.id)
                continue
            payload = json.dumps({"auth_type": "password", "password": password})
            reg = ImageRegistry(
                project_id=cred.project_id,
                name=cred.name,
                provider=RegistryProvider.GIT,
                registry_url="git",
                username=cred.username,
                encrypted_payload=encrypt_secret(payload),
                verify_ssl=True,
                description=cred.description or "Git HTTPS 凭证",
            )
            db.add(reg)
            db.flush()
            cred_to_reg[cred.id] = reg.id

        columns = {col["name"] for col in inspector.get_columns("app_envs")}
        if "git_credential_id" in columns and cred_to_reg:
            rows = db.execute(
                text("SELECT id, git_credential_id FROM app_envs WHERE git_credential_id IS NOT NULL")
            ).fetchall()
            for env_id, cred_id in rows:
                reg_id = cred_to_reg.get(cred_id)
                if reg_id:
                    db.execute(
                        text(
                            "UPDATE app_envs SET git_registry_id = :reg_id "
                            "WHERE id = :env_id AND (git_registry_id IS NULL OR git_registry_id = 0)"
                        ),
                        {"reg_id": reg_id, "env_id": env_id},
                    )

        db.commit()
    except Exception:
        db.rollback()
        logger.exception("git credential migration failed")
    finally:
        db.close()


if __name__ == "__main__":
    run_light_migrations()
    print("light migrations done")
