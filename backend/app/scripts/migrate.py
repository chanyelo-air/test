from sqlalchemy import inspect, text

from app.core.database import engine


def run_light_migrations() -> None:
    """轻量迁移：为已有 SQLite/开发库补充新增列。"""
    inspector = inspect(engine)
    if inspector.has_table("credentials"):
        columns = {col["name"] for col in inspector.get_columns("credentials")}
        if "encrypted_passphrase" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE credentials ADD COLUMN encrypted_passphrase TEXT"))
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
        ):
            if col_name not in columns:
                with engine.begin() as conn:
                    conn.execute(text(f"ALTER TABLE app_envs ADD COLUMN {col_name} {col_type}"))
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
    if inspector.has_table("apps"):
        columns = {col["name"] for col in inspector.get_columns("apps")}
        if "approval_required" not in columns:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE apps ADD COLUMN approval_required BOOLEAN DEFAULT 0"))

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
                        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )

    if inspector.has_table("system_settings"):
        from app.core.database import SessionLocal
        from app.services.system_settings_service import migrate_plaintext_infra_secrets

        db = SessionLocal()
        try:
            migrate_plaintext_infra_secrets(db)
        finally:
            db.close()
