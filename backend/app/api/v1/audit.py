from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import AuditLog, Host, User
from app.schemas import AuditLogListOut, AuditLogOut
from app.services.audit_sanitize import sanitize_audit_detail

router = APIRouter(prefix="/audit", tags=["审计日志"])


@router.get("/logs", response_model=AuditLogListOut)
def list_audit_logs(
    action: str | None = None,
    user_id: int | None = None,
    host_id: int | None = None,
    keyword: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("audit:view")),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    if host_id:
        query = query.filter(AuditLog.host_id == host_id)
    if keyword:
        from app.core.sql_utils import like_contains

        query = query.filter(AuditLog.action.ilike(like_contains(keyword), escape="\\"))

    total = query.count()
    logs = query.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()

    items = []
    for log in logs:
        user = db.query(User).filter(User.id == log.user_id).first() if log.user_id else None
        host = db.query(Host).filter(Host.id == log.host_id).first() if log.host_id else None
        items.append(
            AuditLogOut(
                id=log.id,
                user_id=log.user_id,
                username=user.username if user else None,
                action=log.action,
                resource_type=log.resource_type,
                resource_id=log.resource_id,
                host_id=log.host_id,
                host_name=host.name if host else None,
                detail=sanitize_audit_detail(log.action, log.detail),
                ip_address=log.ip_address,
                created_at=log.created_at,
            )
        )
    return AuditLogListOut(items=items, total=total)
