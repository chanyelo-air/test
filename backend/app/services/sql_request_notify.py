"""SQL 工单 Webhook 通知。"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.models import DatabaseInstance, Project, SqlChangeRequest, User
from app.services.pipeline_approval import resolve_approval_webhook_config
from app.services.system_settings_service import get_cached, get_platform_branding
from app.services.webhook_notify_service import WebhookNotifyError, post_webhook

_NOTIFY_EVENTS = (
    "sql_request.pending",
    "sql_request.scheduled",
    "sql_request.executed",
    "sql_request.failed",
    "sql_request.rejected",
)


def notify_sql_request_webhook(
    db: Session,
    ticket: SqlChangeRequest,
    event: str,
    *,
    operator_name: str | None = None,
) -> None:
    if event not in _NOTIFY_EVENTS:
        return
    enabled = get_cached("pipeline_result_webhook_enabled", db)
    if not enabled:
        return
    config = resolve_approval_webhook_config(db)
    if not config.url:
        return

    applicant = db.query(User).filter(User.id == ticket.applicant_id).first()
    project = db.query(Project).filter(Project.id == ticket.project_id).first()
    inst = db.query(DatabaseInstance).filter(DatabaseInstance.id == ticket.instance_id).first()
    brand = get_platform_branding(db)

    payload = _build_payload(ticket, event, applicant, project, inst, operator_name, brand)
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
    ticket: SqlChangeRequest,
    event: str,
    applicant: User | None,
    project: Project | None,
    inst: DatabaseInstance | None,
    operator_name: str | None,
    brand: dict[str, Any],
) -> dict[str, Any]:
    status_label = {
        "sql_request.pending": "待审批",
        "sql_request.scheduled": "已批准待执行",
        "sql_request.executed": "已执行",
        "sql_request.failed": "执行失败",
        "sql_request.rejected": "已驳回",
    }.get(event, event)
    inst_name = inst.name if inst else "-"
    preview = ticket.sql_text.replace("\n", " ").strip()[:80]
    message = f"SQL 工单 #{ticket.id} · {inst_name} — {preview}"
    data: dict[str, Any] = {
        "event": event,
        "ticket_id": ticket.id,
        "status_label": status_label,
        "applicant": applicant.display_name or applicant.username if applicant else "-",
        "project_name": project.name if project else "-",
        "instance_name": inst_name,
        "risk_level": ticket.risk_level.value if ticket.risk_level else "dml",
        "reason": (ticket.reason or "")[:120],
        "sql_preview": preview,
        "platform_name": brand.get("name", "OpsPlatform"),
        "message": message,
    }
    if operator_name:
        data["operator"] = operator_name
    return data
