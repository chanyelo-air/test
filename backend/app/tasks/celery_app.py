from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "opsplatform",
    broker=settings.celery_broker_url or "memory://",
    backend=settings.celery_result_backend or settings.celery_broker_url or None,
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Shanghai",
    enable_utc=True,
    imports=["app.tasks.pipeline_tasks", "app.tasks.job_tasks"],
    broker_connection_retry_on_startup=True,
    # 长任务（编译/发布）避免单 Worker 预取过多任务导致其它槽位空闲
    worker_prefetch_multiplier=1,
    broker_transport_options={
        "socket_connect_timeout": 10,
        "socket_timeout": 10,
        "visibility_timeout": 3600,
    },
)


def apply_celery_config(db=None) -> None:
    """启动或保存全局配置后，同步 Celery broker/backend（与界面配置一致）。"""
    from app.core.database import SessionLocal
    from app.services.system_settings_service import build_cache, get_cached

    close = False
    if db is None:
        db = SessionLocal()
        close = True
    try:
        import app.services.system_settings_service as svc

        svc._cache = build_cache(db)
        broker = str(get_cached("celery_broker_url", db) or "").strip()
        if not broker:
            broker = str(get_cached("redis_url", db) or "").strip()
        backend = str(get_cached("celery_result_backend", db) or "").strip() or broker
        if broker:
            celery_app.conf.broker_url = broker
            celery_app.conf.result_backend = backend
    finally:
        if close:
            db.close()


@celery_app.task(name="opsplatform.ping")
def ping():
    return "pong"
