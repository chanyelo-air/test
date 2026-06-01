from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import User
from app.schemas import EnvDefinitionOut, PlatformBrandingOut, SystemSettingsOut, SystemSettingsUpdate
from app.services.env_definitions_service import get_env_definitions
from app.services.platform_branding_service import (
    branding_logo_media_type,
    find_branding_logo_file,
)
from app.services.system_settings_service import get_platform_branding, get_settings_view, update_settings

router = APIRouter(prefix="/system/settings", tags=["系统配置"])
public_router = APIRouter(prefix="/system", tags=["系统配置"])


@public_router.get("/branding", response_model=PlatformBrandingOut)
def get_platform_branding_api(db: Session = Depends(get_db)):
    return get_platform_branding(db)


@public_router.get("/env-definitions", response_model=list[EnvDefinitionOut])
def get_env_definitions_api(db: Session = Depends(get_db)):
    return get_env_definitions(db)


@public_router.get("/branding/logo")
def get_platform_logo_file():
    logo = find_branding_logo_file()
    if not logo:
        raise HTTPException(status_code=404, detail="Logo 未配置")
    return FileResponse(logo, media_type=branding_logo_media_type(logo))


@router.get("", response_model=SystemSettingsOut)
def get_system_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:view")),
):
    return get_settings_view(db)


@router.put("", response_model=SystemSettingsOut)
def update_system_settings(
    body: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    return update_settings(db, body.values)
