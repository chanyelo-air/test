from contextlib import asynccontextmanager

import asyncio
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.core.config import settings
from app.middleware.csrf import CsrfMiddleware
from app.middleware.security_headers import SecurityHeadersMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI):
    import logging

    from app.scripts.migrate import run_light_migrations
    from app.services.cloud_sync_scheduler import start_cloud_sync_scheduler, stop_cloud_sync_scheduler
    from app.services.host_probe_scheduler import start_host_probe_scheduler, stop_host_probe_scheduler
    from app.services.job_schedule_service import start_job_schedule_scheduler, stop_job_schedule_scheduler
    from app.services.sql_request_scheduler import start_sql_request_scheduler, stop_sql_request_scheduler
    from app.services.sftp_upload_service import cleanup_expired_uploads

    logger = logging.getLogger(__name__)
    from app.core.security_checks import validate_production_secrets, warn_insecure_defaults

    validate_production_secrets()
    warn_insecure_defaults()
    try:
        run_light_migrations()
    except Exception:
        logger.exception("数据库轻量迁移失败，部分功能可能不可用")
    try:
        from app.core.database import SessionLocal
        from app.services.database_query_guard import reload_query_guard_settings

        with SessionLocal() as db:
            reload_query_guard_settings(db)
    except Exception:
        logger.exception("加载数据库查询限流配置失败")
    try:
        from app.config.platform_capacity import log_capacity_warnings

        log_capacity_warnings()
    except Exception:
        logger.exception("平台容量自检失败")
    try:
        removed = cleanup_expired_uploads()
        if removed:
            logger.info("已清理过期 SFTP 分片上传任务 %s 个", removed)
    except Exception:
        logger.exception("清理 SFTP 分片上传缓存失败")
    start_cloud_sync_scheduler()
    start_host_probe_scheduler()
    start_job_schedule_scheduler()
    start_sql_request_scheduler()

    async def _auto_apply_celery_deferred() -> None:
        await asyncio.sleep(int(os.environ.get("CELERY_AUTO_APPLY_DELAY_SECONDS", "10")))
        from app.core.database import SessionLocal
        from app.services.celery_runtime_service import auto_apply_celery_on_startup

        db = SessionLocal()
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, auto_apply_celery_on_startup, db)
        finally:
            db.close()

    from app.services.audit_queue_service import start_audit_queue_worker, stop_audit_queue_worker

    start_audit_queue_worker()
    asyncio.create_task(_auto_apply_celery_deferred())
    yield
    stop_audit_queue_worker()
    stop_cloud_sync_scheduler()
    stop_host_probe_scheduler()
    stop_job_schedule_scheduler()
    stop_sql_request_scheduler()


_is_prod = settings.app_env.lower() in ("production", "prod")
app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Project-Id", "Accept"],
)
app.add_middleware(CsrfMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
app.include_router(api_router)


@app.get("/health")
def health():
    from app.config.platform_capacity import get_capacity_health
    from app.services.database_query_guard import get_query_guard_stats

    return {
        "status": "ok",
        "app": settings.app_name,
        "db_query": get_query_guard_stats(),
        "capacity": get_capacity_health(),
    }
