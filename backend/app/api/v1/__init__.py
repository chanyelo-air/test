from fastapi import APIRouter

from app.api.v1 import (
    access_requests,
    asset_grants,
    audit,
    auth,
    cloud_sync,
    cmdb,
    dashboard,
    jobs,
    notifications,
    pipeline,
    projects,
    rbac,
    registries,
    security,
    sftp,
    system_settings,
    terminal,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(auth.router)
api_router.include_router(audit.router)
api_router.include_router(dashboard.router)
api_router.include_router(rbac.router)
api_router.include_router(cmdb.router)
api_router.include_router(asset_grants.router)
api_router.include_router(access_requests.router)
api_router.include_router(cloud_sync.router)
api_router.include_router(projects.router)
api_router.include_router(registries.router)
api_router.include_router(pipeline.router)
api_router.include_router(jobs.router)
api_router.include_router(sftp.router)
api_router.include_router(terminal.router)
api_router.include_router(terminal.ws_router)
api_router.include_router(security.router)
api_router.include_router(system_settings.router)
api_router.include_router(system_settings.public_router)
api_router.include_router(notifications.router)
