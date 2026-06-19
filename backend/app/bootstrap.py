"""应用启动时单次数据库初始化（由 entrypoint 调用，避免 uvicorn 多 worker 重复建表）。"""

from __future__ import annotations

import logging

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.security_checks import validate_production_secrets, warn_insecure_defaults
from app.scripts.migrate import run_light_migrations
from app.scripts.seed import seed_database

logger = logging.getLogger(__name__)


def run_bootstrap() -> None:
    validate_production_secrets()
    warn_insecure_defaults()

    logger.info("初始化数据库 schema（%s）", settings.database_url.split("@")[-1][:80])
    Base.metadata.create_all(bind=engine, checkfirst=True)
    run_light_migrations()

    db = SessionLocal()
    try:
        seed_database(db)
        from app.services.job_template_marketplace import ensure_marketplace_defaults

        if ensure_marketplace_defaults(db):
            db.commit()
        from app.services.retention import prune_all_retention
        from app.services.terminal_guard import seed_default_rules
        from app.tasks.celery_app import apply_celery_config

        seed_default_rules(db)
        if any(prune_all_retention(db).values()):
            db.commit()
        apply_celery_config(db)
        from app.services.system_settings_service import sync_ui_persist_from_file

        sync_ui_persist_from_file(db)
        from app.services.pipeline_service import prune_all_pipeline_runs

        if prune_all_pipeline_runs(db):
            db.commit()
    finally:
        db.close()

    from app.api.v1.pipeline import recover_stale_pipeline_runs

    recover_stale_pipeline_runs()
    logger.info("数据库初始化完成")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_bootstrap()
