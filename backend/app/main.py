from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.plugins import get_commercial_plugin, init_commercial_plugin, register_plugin_routers
from app.core.security_checks import validate_production_secrets, warn_insecure_defaults
from app.scripts.migrate import run_light_migrations
from app.scripts.seed import seed_database


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_commercial_plugin()
    validate_production_secrets()
    warn_insecure_defaults()
    Base.metadata.create_all(bind=engine)
    run_light_migrations()
    db = SessionLocal()
    try:
        seed_database(db)
        plugin = get_commercial_plugin()
        if plugin:
            plugin.on_startup(db)
        from app.tasks.celery_app import apply_celery_config

        apply_celery_config(db)
        from app.api.v1.pipeline import recover_stale_pipeline_runs
        from app.services.pipeline_service import prune_all_pipeline_runs

        recover_stale_pipeline_runs()
        if prune_all_pipeline_runs(db):
            db.commit()
    finally:
        db.close()
    yield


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
app.include_router(api_router)
register_plugin_routers(api_router)


@app.get("/health")
def health():
    from app.core.edition import edition_info

    return {"status": "ok", "app": settings.app_name, **edition_info()}
