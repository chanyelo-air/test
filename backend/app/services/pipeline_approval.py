"""发布审批：Webhook 推送验证码。"""

from __future__ import annotations

import hashlib
import secrets
import string
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import App, AppEnv, PipelineRun, Project, User
from app.services.datetime_display import format_display_datetime
from app.services.pipeline_build_number import resolve_run_build_number
from app.services.system_settings_service import get_cached, get_platform_branding, global_webhook_configured
from app.services.webhook_notify_service import WebhookNotifyError, post_webhook, resolve_webhook_type


class PipelineApprovalError(Exception):
    pass


@dataclass
class ApprovalWebhookConfig:
    url: str
    configured_type: str
    effective_type: str
    source: str


_CODE_ALPHABET = string.digits + string.ascii_uppercase
_MIN_CODE_LENGTH = 8
_MAX_CODE_LENGTH = 12


def _normalize_code_length(length: int | None) -> int:
    size = length or settings.pipeline_approval_code_length
    return max(_MIN_CODE_LENGTH, min(int(size), _MAX_CODE_LENGTH))


def generate_verification_code(db: Session | None = None, length: int | None = None) -> str:
    if length is None and db is not None:
        length = int(get_cached("pipeline_approval_code_length", db) or _MIN_CODE_LENGTH)
    size = _normalize_code_length(length)
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(size))


def hash_verification_code(code: str) -> str:
    raw = f"{settings.jwt_secret_key}:pipeline-approval:{code.strip()}"
    return hashlib.sha256(raw.encode()).hexdigest()


def verify_verification_code(code: str, code_hash: str | None) -> bool:
    if not code_hash or not code.strip():
        return False
    return secrets.compare_digest(hash_verification_code(code.strip()), code_hash)


def code_is_expired(run: PipelineRun) -> bool:
    if not run.approval_code_expires_at:
        return True
    expires = run.approval_code_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) > expires


def assign_verification_code(db: Session, run: PipelineRun) -> str:
    code = generate_verification_code(db)
    run.approval_code_hash = hash_verification_code(code)
    ttl = int(get_cached("pipeline_approval_code_ttl_seconds", db) or settings.pipeline_approval_code_ttl_seconds)
    run.approval_code_expires_at = datetime.now(timezone.utc) + timedelta(seconds=ttl)
    return code


def _build_webhook_payload(db: Session, run: PipelineRun, code: str) -> dict[str, Any]:
    app = db.query(App).filter(App.id == run.app_id).first()
    env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
    project = db.query(Project).filter(Project.id == run.project_id).first()
    user = db.query(User).filter(User.id == run.triggered_by).first()
    image_repo = env.image_repo if env else ""
    expires = run.approval_code_expires_at
    build_number = resolve_run_build_number(db, run, persist=False)
    return {
        "event": "pipeline.approval_required",
        "run_id": run.id,
        "build_number": build_number,
        "build_id": getattr(run, "build_id", None),
        "project_id": run.project_id,
        "project_name": project.name if project else None,
        "app_id": run.app_id,
        "app_name": app.name if app else None,
        "env_name": env.env_name if env else None,
        "image_repo": image_repo,
        "image_tag": run.image_tag,
        "image": f"{image_repo}:{run.image_tag}" if image_repo else run.image_tag,
        "triggered_by": user.username if user else None,
        "verification_code": code,
        "expires_at": format_display_datetime(expires, db=db),
        "message": (
            f"【发布审批】{app.name if app else '-'} / {env.env_name if env else '-'} "
            f"→ {image_repo}:{run.image_tag}，Build #{build_number}，验证码 {code}，"
            f"请在 {get_platform_branding(db)['name']} 发布流水线输入验证码完成审批"
        ),
    }


def resolve_approval_webhook_config(db: Session) -> ApprovalWebhookConfig:
    url = str(get_cached("pipeline_approval_webhook_url", db) or "").strip()
    configured_type = str(get_cached("pipeline_approval_webhook_type", db) or "auto").strip()
    source = "global"

    if not url:
        url = (settings.pipeline_approval_webhook_url or "").strip()
        configured_type = (settings.pipeline_approval_webhook_type or "auto").strip()
        source = "env" if url else "none"

    effective_type = resolve_webhook_type(configured_type, url) if url else configured_type
    return ApprovalWebhookConfig(
        url=url,
        configured_type=configured_type,
        effective_type=effective_type,
        source=source,
    )


def _dispatch_webhook(
    db: Session,
    config: ApprovalWebhookConfig,
    message: str,
    payload: dict[str, Any],
    *,
    error_prefix: str,
) -> None:
    if not config.url:
        raise PipelineApprovalError("未配置审批 Webhook，请在「系统管理 → 全局配置」中配置")
    timeout = int(get_cached("pipeline_approval_webhook_timeout_seconds", db) or 10)
    try:
        post_webhook(
            config.url,
            config.configured_type,
            message,
            payload,
            timeout=timeout,
        )
    except WebhookNotifyError as exc:
        raise PipelineApprovalError(f"{error_prefix} ({config.source}): {exc}") from exc


def send_approval_webhook(db: Session, run: PipelineRun, code: str) -> None:
    config = resolve_approval_webhook_config(db)
    payload = _build_webhook_payload(db, run, code)
    _dispatch_webhook(db, config, payload["message"], payload, error_prefix="Webhook 发送失败")


def verify_run_approval_code(run: PipelineRun, code: str) -> None:
    if code_is_expired(run):
        raise PipelineApprovalError("验证码已过期，请重新提交发布或重发验证码")
    if not verify_verification_code(code, run.approval_code_hash):
        raise PipelineApprovalError("验证码错误")


def env_requires_approval(env: AppEnv | None) -> bool:
    return bool(env and getattr(env, "approval_required", False))


def ensure_approval_ready(db: Session, env: AppEnv) -> None:
    if not env_requires_approval(env):
        return
    if not global_webhook_configured(db):
        raise PipelineApprovalError("该任务环境已启用发布审批，请先在「系统管理 → 全局配置」中配置 Webhook")


def app_requires_approval(app: App | None) -> bool:
    """已废弃：审批按任务环境配置，保留别名避免旧引用报错。"""
    return False
