from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import User
from app.schemas import (
    CeleryApplyOut,
    CeleryStatusOut,
    EnvDefinitionOut,
    MessageOut,
    PlatformBrandingOut,
    SystemSettingsOut,
    SystemSettingsUpdate,
)
from app.services.celery_runtime_service import apply_celery_deployment
from app.services.celery_status_service import get_celery_status
from app.services.env_definitions_service import get_env_definitions
from app.services.ldap import ldap_service
from app.services.pipeline_approval import generate_verification_code
from app.services.platform_branding_service import (
    branding_logo_media_type,
    delete_branding_logo,
    find_branding_logo_file,
    save_branding_logo,
)
from app.services.system_settings_service import (
    SECRET_KEYS,
    get_cached,
    get_platform_branding,
    get_settings_view,
    update_settings,
)
from app.services.audit_service import client_ip, record_audit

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


@router.post("/platform-logo", response_model=PlatformBrandingOut)
async def upload_platform_logo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="请选择 Logo 文件")
    await save_branding_logo(db, file)
    return get_platform_branding(db)


@router.delete("/platform-logo", response_model=MessageOut)
def remove_platform_logo(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    delete_branding_logo(db)
    return MessageOut(message="Logo 已删除")


@router.get("/celery-status", response_model=CeleryStatusOut)
def read_celery_status(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:view")),
):
    return get_celery_status(db)


@router.post("/apply-celery", response_model=CeleryApplyOut)
def apply_celery_workers(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    """按全局配置重启/扩容 Celery 容器（需挂载 docker.sock，可选 CELERY_DEPLOY_COMPOSE_FILE）。"""
    return apply_celery_deployment(db)


@router.get("", response_model=SystemSettingsOut)
def get_system_settings(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:view")),
):
    return get_settings_view(db)


@router.put("", response_model=SystemSettingsOut)
def update_system_settings(
    body: SystemSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("settings:manage")),
):
    try:
        result = update_settings(db, body.values)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    changed_keys = sorted((body.values or {}).keys())
    if changed_keys:
        record_audit(
            db,
            user_id=user.id,
            action="settings:update",
            resource_type="system_settings",
            detail={
                "keys": changed_keys,
                "secret_keys": [k for k in changed_keys if k in SECRET_KEYS],
            },
            ip_address=client_ip(request),
            actor_username=user.username,
        )
    return result


@router.post("/test-ldap")
def test_ldap_settings(
    body: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    values = dict(body.values or {})
    if values:
        try:
            update_settings(db, values)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    server_url = str(values.get("ldap_server") or get_cached("ldap_server", db) or "").strip()
    working_url, probe_errors = ldap_service.probe_servers(server_url or None)
    if not working_url:
        detail = "所有地址均无法连接 LDAP：\n" + "\n".join(probe_errors)
        detail += "\n\n请确认：1) 已启动 LDAP（docker compose -f docker-compose.ldap.yml up -d）"
        detail += "  2) 389 端口已映射  3) 平台 backend 与 LDAP 网络互通"
        raise HTTPException(status_code=400, detail=detail)
    msg = f"LDAP 连接成功：{working_url}"
    if server_url and server_url != working_url:
        msg += f"（您填写的 {server_url} 不可用，请改用 {working_url}）"
    bind_dn = str(values.get("ldap_bind_dn") or get_cached("ldap_bind_dn", db) or "").strip()
    bind_password = values.get("ldap_bind_password")
    if bind_password == "********":
        bind_password = get_cached("ldap_bind_password", db)
    bind_password = str(bind_password or "").strip()
    if bind_dn and bind_password:
        ok_bind, bind_msg = ldap_service.test_admin_bind(
            db, server_url=working_url, bind_dn=bind_dn, bind_password=bind_password
        )
        if not ok_bind:
            raise HTTPException(status_code=400, detail=f"服务器已连通，但 {bind_msg}")
        return {"message": f"{msg}；{bind_msg}"}
    return {"message": msg}


@router.post("/test-webhook")
def test_webhook_settings(
    body: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    if body.values:
        try:
            update_settings(db, body.values)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    url = get_cached("pipeline_approval_webhook_url", db)
    webhook_type = get_cached("pipeline_approval_webhook_type", db)
    if not url:
        raise HTTPException(status_code=400, detail="请先填写 Webhook 地址")
    try:
        from app.services.webhook_notify_service import post_webhook, resolve_webhook_type

        code = generate_verification_code(db)
        message = f"【系统配置测试】Webhook 连通性测试，验证码 {code}"
        payload = {
            "event": "pipeline.approval_test",
            "project_name": "全局配置",
            "verification_code": code,
            "message": message,
        }
        post_webhook(
            url,
            resolve_webhook_type(str(webhook_type), url),
            message,
            payload,
            timeout=int(get_cached("pipeline_approval_webhook_timeout_seconds", db) or 10),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"message": f"测试消息已发送，验证码 {code}（仅用于连通性测试）"}
