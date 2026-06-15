"""发布结果 Webhook 通知：成功 / 失败 / 回滚 / 驳回。"""

from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import App, AppEnv, PipelineRun, Project, User
from app.services.datetime_display import format_display_datetime
from app.services.pipeline_build_number import resolve_run_build_number
from app.services.pipeline_approval import resolve_approval_webhook_config
from app.services.redis_lock import claim_once
from app.services.system_settings_service import get_cached, get_platform_branding
from app.services.webhook_notify_service import WebhookNotifyError, post_webhook

logger = logging.getLogger(__name__)

_NOTIFY_STATUSES = frozenset({"success", "failed", "rolled_back", "rejected"})
_STATUS_LABELS = {
    "success": "发布成功",
    "failed": "发布失败",
    "rolled_back": "回滚完成",
    "rejected": "审批驳回",
}
_local_sent: set[int] = set()
_local_sent_lock = threading.Lock()


def _result_notify_enabled(db: Session) -> bool:
    return bool(get_cached("pipeline_result_webhook_enabled", db))


def _claim_notify_slot(run_id: int) -> bool:
    if not claim_once(f"notify:pipeline:result:{run_id}"):
        return False
    with _local_sent_lock:
        if run_id in _local_sent:
            return False
        _local_sent.add(run_id)
        return True


def _duration_seconds(run: PipelineRun) -> int | None:
    if not run.finished_at or not run.created_at:
        return None
    start = run.created_at
    end = run.finished_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return max(0, int((end - start).total_seconds()))


def _format_duration(seconds: int | None) -> str:
    if seconds is None:
        return "-"
    if seconds < 60:
        return f"{seconds} 秒"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} 分 {sec} 秒"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} 小时 {minutes} 分"


def _extract_summary(run: PipelineRun) -> str:
    logs = (run.logs or "").strip()
    if not logs:
        return _STATUS_LABELS.get(run.status, run.status)
    if run.status == "rejected":
        match = re.search(r"审批驳回.*原因：(.+)$", logs, re.MULTILINE)
        if match:
            return match.group(1).strip()
        return "审批驳回"
    if "已取消" in logs:
        return "任务已取消"
    for line in reversed(logs.splitlines()):
        text = line.strip()
        if text.startswith("ERROR:"):
            return text.removeprefix("ERROR:").strip() or "执行失败"
        if "FAILURE" in text or "失败" in text:
            return text[:200]
    if run.status == "success":
        return "发布任务已完成"
    if run.status == "rolled_back":
        return "容器已回滚至 backup 版本"
    return _STATUS_LABELS.get(run.status, run.status)


def build_result_payload(db: Session, run: PipelineRun) -> dict[str, Any]:
    app = db.query(App).filter(App.id == run.app_id).first()
    env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
    project = db.query(Project).filter(Project.id == run.project_id).first()
    user = db.query(User).filter(User.id == run.triggered_by).first()
    approver = db.query(User).filter(User.id == run.approved_by).first() if run.approved_by else None
    image_repo = env.image_repo if env else ""
    deploy_type = (getattr(run, "deploy_type", None) or getattr(env, "deploy_type", None) or "docker").strip()
    status_label = _STATUS_LABELS.get(run.status, run.status)
    summary = _extract_summary(run)
    duration = _duration_seconds(run)
    platform = get_platform_branding(db)["name"]
    build_no = resolve_run_build_number(db, run, persist=False)
    ref_label = "分支" if (run.git_ref_type or "").strip().lower() == "branch" else "Tag"
    version_text = f"{ref_label} `{run.image_tag}`" if deploy_type == "git" else f"`{run.image_tag}`"
    if image_repo and deploy_type != "git":
        version_text = f"`{image_repo}:{run.image_tag}`"

    message = (
        f"【{status_label}】{app.name if app else '-'} / {env.env_name if env else '-'} "
        f"→ {version_text} · {summary} · 耗时 {_format_duration(duration)} · {platform}"
    )
    return {
        "event": "pipeline.result",
        "run_id": run.id,
        "status": run.status,
        "status_label": status_label,
        "summary": summary,
        "project_id": run.project_id,
        "project_name": project.name if project else None,
        "app_id": run.app_id,
        "app_name": app.name if app else None,
        "env_name": env.env_name if env else None,
        "deploy_type": deploy_type,
        "image_repo": image_repo,
        "image_tag": run.image_tag,
        "image": f"{image_repo}:{run.image_tag}" if image_repo else run.image_tag,
        "build_number": build_no,
        "current_step": run.current_step,
        "triggered_by": user.username if user else None,
        "approved_by": approver.username if approver else None,
        "duration_seconds": duration,
        "duration_text": _format_duration(duration),
        "finished_at": format_display_datetime(run.finished_at, db=db),
        "message": message,
    }


def _notify_pipeline_result(db: Session, run: PipelineRun) -> None:
    if run.status not in _NOTIFY_STATUSES:
        return
    if not run.finished_at:
        return
    if not _result_notify_enabled(db):
        return
    config = resolve_approval_webhook_config(db)
    if not config.url:
        return
    if not _claim_notify_slot(run.id):
        return

    payload = build_result_payload(db, run)
    timeout = int(get_cached("pipeline_approval_webhook_timeout_seconds", db) or 10)
    try:
        post_webhook(
            config.url,
            config.configured_type,
            payload["message"],
            payload,
            timeout=timeout,
        )
    except WebhookNotifyError as exc:
        logger.warning("pipeline result webhook failed run_id=%s: %s", run.id, exc)


def notify_pipeline_result(run_id: int) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if run:
            _notify_pipeline_result(db, run)
    except Exception:
        logger.exception("pipeline result notify failed run_id=%s", run_id)
    finally:
        db.close()
