from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.core.config import settings
from app.middleware.csrf import CsrfMiddleware


@asynccontextmanager
async def lifespan(_: FastAPI):
    import logging

    from app.scripts.migrate import run_light_migrations
    from app.services.cloud_sync_scheduler import start_cloud_sync_scheduler, stop_cloud_sync_scheduler

    logger = logging.getLogger(__name__)
    try:
        run_light_migrations()
    except Exception:
        logger.exception("数据库轻量迁移失败，部分功能可能不可用")
    start_cloud_sync_scheduler()
    yield
    stop_cloud_sync_scheduler()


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
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(CsrfMiddleware)
app.include_router(api_router)


@app.get("/health")
def health():
    return {"status": "ok", "app": settings.app_name}
