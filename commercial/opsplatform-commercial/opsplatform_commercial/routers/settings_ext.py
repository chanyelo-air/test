"""系统配置商业扩展（LDAP 测试、Webhook 测试、Logo）。"""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import User
from app.schemas import MessageOut, PlatformBrandingOut, SystemSettingsUpdate
from app.services.system_settings_service import get_cached, get_platform_branding, update_settings
from opsplatform_commercial.deps import require_commercial_active, require_commercial_feature
from opsplatform_commercial.services.branding import (
    delete_branding_logo,
    save_branding_logo,
)
from opsplatform_commercial.services.ldap import ldap_service
from opsplatform_commercial.services.pipeline_approval import generate_verification_code

router = APIRouter(prefix="/system/settings", tags=["系统配置-商业"])


@router.post(
    "/platform-logo",
    response_model=PlatformBrandingOut,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("branding"))],
)
async def upload_platform_logo(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    if not file.filename:
        raise HTTPException(status_code=400, detail="请选择 Logo 文件")
    await save_branding_logo(db, file)
    return get_platform_branding(db)


@router.delete(
    "/platform-logo",
    response_model=MessageOut,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("branding"))],
)
def remove_platform_logo(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    delete_branding_logo(db)
    return MessageOut(message="Logo 已删除")


@router.post(
    "/test-ldap",
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("ldap"))],
)
def test_ldap_settings(
    body: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    values = dict(body.values or {})
    if values:
        update_settings(db, values)
    server_url = str(values.get("ldap_server") or get_cached("ldap_server", db) or "").strip()
    working_url, probe_errors = ldap_service.probe_servers(server_url or None)
    if not working_url:
        detail = "所有地址均无法连接 LDAP：\n" + "\n".join(probe_errors)
        raise HTTPException(status_code=400, detail=detail)
    msg = f"LDAP 连接成功：{working_url}"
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


@router.post(
    "/test-webhook",
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("pipeline_approval"))],
)
def test_webhook_settings(
    body: SystemSettingsUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("settings:manage")),
):
    if body.values:
        update_settings(db, body.values)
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
