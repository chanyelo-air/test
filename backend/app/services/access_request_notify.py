"""访问工单 Webhook 通知：复用 CI/CD 审批 Webhook，发送到企业微信/钉钉机器人。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import AccessRequest, Project, User
from app.services.pipeline_approval import resolve_approval_webhook_config
from app.services.system_settings_service import get_cached, get_platform_branding
from app.services.webhook_notify_service import WebhookNotifyError, post_webhook

_NOTIFY_EVENTS = ("access_request.pending", "access_request.approved", "access_request.rejected")


def _ticket_is_notifiable(ticket: AccessRequest) -> bool:
    return ticket.status in ("pending", "approved", "rejected")


def notify_access_request_webhook(
    db: Session,
    ticket: AccessRequest,
    event: str,
    *,
    operator_name: str | None = None,
) -> None:
    """发送工单 Webhook 通知。"""
    if event not in _NOTIFY_EVENTS:
        return
    if not _ticket_is_notifiable(ticket):
        return

    enabled = get_cached("pipeline_result_webhook_enabled", db)
    if not enabled:
        return

    config = resolve_approval_webhook_config(db)
    if not config.url:
        return

    applicant = db.query(User).filter(User.id == ticket.applicant_id).first()
    project = db.query(Project).filter(Project.id == ticket.project_id).first()
    brand = get_platform_branding(db)

    payload = _build_payload(ticket, event, applicant, project, operator_name, brand)
    try:
        post_webhook(
            config.url,
            config.configured_type,
            payload["message"],
            payload,
            timeout=10,
        )
    except WebhookNotifyError:
        pass


def _build_payload(
    ticket: AccessRequest,
    event: str,
    applicant: User | None,
    project: Project | None,
    operator_name: str | None,
    brand: dict[str, Any],
) -> dict[str, Any]:
    target_desc = _format_targets(ticket)
    status_label = _event_status_label(event)
    reason = (ticket.reason or "")[:120]

    message = (
        f"工单 #{ticket.id}：{target_desc} — {reason[:60]}"
    )

    data: dict[str, Any] = {
        "event": event,
        "ticket_id": ticket.id,
        "status_label": status_label,
        "applicant": applicant.display_name or applicant.username if applicant else "-",
        "project_name": project.name if project else "-",
        "reason": reason,
        "target": target_desc,
        "created_at": ticket.created_at.isoformat() if ticket.created_at else "",
        "platform_name": brand.get("name", "OpsPlatform"),
        "message": message,
    }

    if operator_name:
        data["operator"] = operator_name

    return data


def _format_targets(ticket: AccessRequest) -> str:
    parts: list[str] = []
    if ticket.target_host_ids:
        parts.append(f"{len(ticket.target_host_ids)} 台主机")
    if ticket.target_app_ids:
        parts.append(f"{len(ticket.target_app_ids)} 个应用")
    return "、".join(parts) if parts else "-"


def _event_status_label(event: str) -> str:
    return {
        "access_request.pending": "待审批",
        "access_request.approved": "已通过",
        "access_request.rejected": "已驳回",
    }.get(event, event)


def format_display_datetime(dt, *, db: Session | None = None) -> str:
    """简单格式化显示时间，复用平台设置。"""
    from datetime import timezone
    if dt is None:
        return "-"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
