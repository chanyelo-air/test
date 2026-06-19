from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, cast, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.sql_utils import escape_like, like_contains
from app.middleware.permissions import require_permission
from app.models import AuditLog, Host, User
from app.schemas import AuditActionListOut, AuditActionOut, AuditLogListOut, AuditLogOut
from app.services.audit_sanitize import sanitize_audit_detail
from app.services.audit_service import ACTION_LABELS, action_label

router = APIRouter(prefix="/audit", tags=["审计日志"])


def _resolve_username(log: AuditLog, user: User | None) -> str | None:
    if user:
        return user.username
    detail = log.detail or {}
    actor = detail.get("actor_username")
    if isinstance(actor, str) and actor.strip():
        return actor.strip()
    if log.user_id:
        return f"用户#{log.user_id}"
    return None


def _build_items(db: Session, logs: list[AuditLog]) -> list[AuditLogOut]:
    user_ids = {log.user_id for log in logs if log.user_id}
    host_ids = {log.host_id for log in logs if log.host_id}
    users_map = (
        {u.id: u for u in db.query(User).filter(User.id.in_(user_ids)).all()} if user_ids else {}
    )
    hosts_map = (
        {h.id: h for h in db.query(Host).filter(Host.id.in_(host_ids)).all()} if host_ids else {}
    )
    items: list[AuditLogOut] = []
    for log in logs:
        user = users_map.get(log.user_id) if log.user_id else None
        host = hosts_map.get(log.host_id) if log.host_id else None
        items.append(
            AuditLogOut(
                id=log.id,
                user_id=log.user_id,
                username=_resolve_username(log, user),
                action=log.action,
                action_label=action_label(log.action),
                resource_type=log.resource_type,
                resource_id=log.resource_id,
                host_id=log.host_id,
                host_name=host.name if host else None,
                detail=sanitize_audit_detail(log.action, log.detail),
                ip_address=log.ip_address,
                created_at=log.created_at,
            )
        )
    return items


@router.get("/actions", response_model=AuditActionListOut)
def list_audit_actions(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("audit:view")),
):
    db_actions = [row[0] for row in db.query(AuditLog.action).distinct().order_by(AuditLog.action).all()]
    actions = sorted(set(ACTION_LABELS) | set(db_actions))
    return AuditActionListOut(
        items=[AuditActionOut(action=a, label=action_label(a)) for a in actions]
    )


@router.get("/logs", response_model=AuditLogListOut)
def list_audit_logs(
    action: str | None = None,
    action_prefix: str | None = None,
    user_id: int | None = None,
    host_id: int | None = None,
    keyword: str | None = None,
    sql_ticket_id: int | None = None,
    start_time: datetime | None = None,
    end_time: datetime | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("audit:view")),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if action_prefix:
        prefix = escape_like(action_prefix.strip())
        query = query.filter(AuditLog.action.like(f"{prefix}%", escape="\\"))
    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    if host_id:
        query = query.filter(AuditLog.host_id == host_id)
    if sql_ticket_id:
        needle = f'"sql_ticket_id": {sql_ticket_id}'
        query = query.filter(cast(AuditLog.detail, String).like(f"%{needle}%", escape="\\"))
    if start_time:
        query = query.filter(AuditLog.created_at >= start_time)
    if end_time:
        query = query.filter(AuditLog.created_at <= end_time)
    if keyword:
        like = like_contains(keyword.strip())
        query = (
            query.outerjoin(User, AuditLog.user_id == User.id)
            .outerjoin(Host, AuditLog.host_id == Host.id)
            .filter(
                or_(
                    AuditLog.action.ilike(like, escape="\\"),
                    User.username.ilike(like, escape="\\"),
                    Host.name.ilike(like, escape="\\"),
                    cast(AuditLog.detail, String).ilike(like, escape="\\"),
                )
            )
        )

    total = query.count()
    logs = query.order_by(AuditLog.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return AuditLogListOut(items=_build_items(db, logs), total=total)
