from fastapi import APIRouter

from opsplatform_commercial.routers import asset_grants, cloud_sync, security, settings_ext


def get_commercial_routers() -> list[APIRouter]:
    return [
        asset_grants.router,
        cloud_sync.router,
        security.router,
        settings_ext.router,
    ]
