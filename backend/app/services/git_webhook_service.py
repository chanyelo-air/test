"""Git Push Webhook：代码推送后自动触发 Git 编译发布。"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret, encrypt_secret
from app.models import App, AppEnv, PipelineRun, ProjectMember, User
from app.services.app_env_service import resolve_env_hosts
from app.services.git_repo_match import repo_matches_env
from app.services.pipeline_build_number import next_build_number
from app.services.pipeline_queue_service import (
    is_duplicate_webhook_commit,
    should_queue_webhook_run,
)
from app.services.ref_filter import assert_name_allowed

_GITHUB_ZERO_SHA = "0" * 40


@dataclass
class GitPushEvent:
    ref_type: str  # branch | tag
    ref_name: str
    commit_sha: str | None
    provider: str


@dataclass
class WebhookTriggerResult:
    status: str  # triggered | skipped | ignored
    message: str
    run_id: int | None = None


def new_webhook_token() -> str:
    return secrets.token_urlsafe(32)


def webhook_path(token: str) -> str:
    return f"/api/v1/hooks/git/{token}"


def build_git_webhook_url(db: Session, token: str) -> str:
    from app.services.system_settings_service import get_cached

    base = str(get_cached("platform_public_base_url", db) or "").strip().rstrip("/")
    path = webhook_path(token)
    return f"{base}{path}" if base else path


def ensure_webhook_token(env: AppEnv) -> str:
    token = (getattr(env, "git_webhook_token", None) or "").strip()
    if not token:
        token = new_webhook_token()
        env.git_webhook_token = token
    return token


def rotate_webhook_token(env: AppEnv) -> str:
    token = new_webhook_token()
    env.git_webhook_token = token
    return token


def set_webhook_secret(env: AppEnv, secret: str | None) -> None:
    raw = (secret or "").strip()
    env.git_webhook_secret = encrypt_secret(raw) if raw else None


def read_webhook_secret(env: AppEnv) -> str:
    payload = getattr(env, "git_webhook_secret", None)
    if not payload:
        return ""
    try:
        return decrypt_secret(payload).strip()
    except Exception:
        return ""


def resolve_env_by_webhook_token(db: Session, token: str) -> AppEnv | None:
    needle = (token or "").strip()
    if not needle:
        return None
    return (
        db.query(AppEnv)
        .filter(
            AppEnv.git_webhook_enabled.is_(True),
            AppEnv.git_webhook_token == needle,
        )
        .first()
    )


def verify_webhook_signature(
    *,
    body: bytes,
    headers: dict[str, str],
    secret: str,
) -> bool:
    if not secret:
        return True

    github_sig = headers.get("x-hub-signature-256") or headers.get("X-Hub-Signature-256")
    if github_sig:
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, github_sig.strip())

    gitee_sig = headers.get("x-gitee-token") or headers.get("X-Gitee-Token")
    if gitee_sig:
        return hmac.compare_digest(gitee_sig.strip(), secret)

    gitlab_token = headers.get("x-gitlab-token") or headers.get("X-Gitlab-Token")
    if gitlab_token:
        return hmac.compare_digest(gitlab_token.strip(), secret)

    generic = headers.get("x-webhook-secret") or headers.get("X-Webhook-Secret")
    if generic:
        return hmac.compare_digest(generic.strip(), secret)

    gitea_sig = headers.get("x-gitea-signature") or headers.get("X-Gitea-Signature")
    if gitea_sig:
        expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        received = gitea_sig.strip().removeprefix("sha256=").strip()
        return hmac.compare_digest(expected, received)

    return False


def _parse_ref(ref: str) -> tuple[str, str] | None:
    value = (ref or "").strip()
    if value.startswith("refs/heads/"):
        return "branch", value.removeprefix("refs/heads/")
    if value.startswith("refs/tags/"):
        return "tag", value.removeprefix("refs/tags/")
    return None


def parse_push_event(payload: dict[str, Any], headers: dict[str, str]) -> GitPushEvent | None:
    event = (
        headers.get("x-github-event")
        or headers.get("X-GitHub-Event")
        or headers.get("x-gitea-event")
        or headers.get("X-Gitea-Event")
        or headers.get("x-gitee-event")
        or headers.get("X-Gitee-Event")
        or headers.get("x-gitlab-event")
        or headers.get("X-Gitlab-Event")
        or ""
    ).strip().lower()

    if event in {"ping", "pong"}:
        return None
    if event and event not in {"push", "push hook", "tag push hook"}:
        return None

    ref = str(payload.get("ref") or "").strip()
    parsed = _parse_ref(ref)
    if not parsed:
        return None

    ref_type, ref_name = parsed
    after = str(payload.get("after") or payload.get("checkout_sha") or "").strip()
    if after == _GITHUB_ZERO_SHA:
        return None

    provider = "generic"
    if headers.get("x-gitea-event") or headers.get("X-Gitea-Event"):
        provider = "gitea"
    elif headers.get("x-github-event") or headers.get("X-GitHub-Event"):
        provider = "github"
    elif headers.get("x-gitee-event") or headers.get("X-Gitee-Event"):
        provider = "gitee"
    elif headers.get("x-gitlab-event") or headers.get("X-Gitlab-Event"):
        provider = "gitlab"

    return GitPushEvent(
        ref_type=ref_type,
        ref_name=ref_name,
        commit_sha=after or None,
        provider=provider,
    )


def _resolve_trigger_user_id(db: Session, project_id: int) -> int:
    admin = (
        db.query(User)
        .filter(User.is_active.is_(True), User.is_superuser.is_(True))
        .order_by(User.id.asc())
        .first()
    )
    if admin:
        return admin.id
    member = (
        db.query(User)
        .join(ProjectMember, ProjectMember.user_id == User.id)
        .filter(ProjectMember.project_id == project_id, User.is_active.is_(True))
        .order_by(User.id.asc())
        .first()
    )
    if member:
        return member.id
    fallback = db.query(User).filter(User.is_active.is_(True)).order_by(User.id.asc()).first()
    if fallback:
        return fallback.id
    raise HTTPException(status_code=500, detail="系统无可用用户，无法触发 Webhook 发布")


def _cancel_stale_dispatch_runs(db: Session, project_id: int, app_id: int) -> None:
    stale = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_id == app_id,
            PipelineRun.status.in_(("queued", "pending")),
            PipelineRun.current_step.is_(None),
        )
        .all()
    )
    if not stale:
        return
    now = datetime.now(timezone.utc)
    for run in stale:
        run.status = "failed"
        run.finished_at = now
        run.logs = (run.logs or "") + "\n发布超时：任务未被 Worker 执行，已自动取消。请重新发布。"
    db.commit()


def trigger_pipeline_from_webhook(
    db: Session,
    env: AppEnv,
    event: GitPushEvent,
    *,
    payload: dict[str, Any] | None = None,
) -> WebhookTriggerResult:
    if not env.git_webhook_enabled:
        return WebhookTriggerResult("ignored", "Webhook 未启用")

    deploy_type = (getattr(env, "deploy_type", None) or "docker").strip().lower()
    if deploy_type != "git":
        return WebhookTriggerResult("ignored", "任务不是 Git 发布类型")

    if not (env.git_repo_url or "").strip():
        return WebhookTriggerResult("skipped", "任务未配置 Git 仓库地址")

    if payload is not None and not repo_matches_env(payload, env.git_repo_url or ""):
        return WebhookTriggerResult("ignored", "推送仓库与任务配置的 Git 地址不匹配")

    if event.commit_sha:
        dup = is_duplicate_webhook_commit(db, env.id, event.commit_sha)
        if dup:
            label = f"Build #{dup.build_number}" if dup.build_number else f"#{dup.id}"
            return WebhookTriggerResult(
                "deduplicated",
                f"commit {event.commit_sha[:12]} 已触发过发布（{label}，{dup.status}），已忽略",
                run_id=dup.id,
            )

    ref_mode = (getattr(env, "git_ref_mode", None) or "both").strip().lower()
    if ref_mode == "tag" and event.ref_type != "tag":
        return WebhookTriggerResult("ignored", f"任务仅允许 Tag 发布，忽略分支推送 {event.ref_name}")
    if ref_mode == "branch" and event.ref_type != "branch":
        return WebhookTriggerResult("ignored", f"任务仅允许分支发布，忽略 Tag 推送 {event.ref_name}")

    try:
        assert_name_allowed(
            event.ref_name,
            getattr(env, "git_ref_filter", None),
            label="Git 引用",
        )
    except ValueError as exc:
        return WebhookTriggerResult("ignored", str(exc))

    app = db.query(App).filter(App.id == env.app_id).first()
    if not app:
        return WebhookTriggerResult("skipped", "应用不存在")

    project_id = app.project_id
    publish_target = (getattr(env, "publish_target", None) or "remote").strip().lower()
    if publish_target == "remote" and not resolve_env_hosts(db, env):
        return WebhookTriggerResult("skipped", "远程发布需绑定 CMDB 子目录或宿主机")

    pending = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_env_id == env.id,
            PipelineRun.status == "pending_approval",
        )
        .first()
    )
    if pending:
        return WebhookTriggerResult("skipped", "该任务环境已有待审批的发布单，已忽略本次推送")

    queue_wait = should_queue_webhook_run(db, project_id, app.id)
    if not queue_wait:
        _cancel_stale_dispatch_runs(db, project_id, app.id)

    build_number = next_build_number(db, env.id)
    triggered_by = _resolve_trigger_user_id(db, project_id)
    commit_note = f"，commit {event.commit_sha[:12]}" if event.commit_sha else ""
    initial_status = "queued" if queue_wait else "pending"
    queue_note = "\n已加入发布队列，等待当前任务完成后自动执行…\n" if queue_wait else ""
    run = PipelineRun(
        project_id=project_id,
        app_id=app.id,
        app_env_id=env.id,
        image_tag=event.ref_name,
        deploy_type="git",
        git_ref_type=event.ref_type,
        build_number=build_number,
        build_id=str(build_number),
        publish_target=publish_target,
        git_commit_sha=event.commit_sha,
        trigger_source="webhook",
        status=initial_status,
        triggered_by=triggered_by,
        logs=(
            f"Git Webhook 自动触发（{event.provider} {event.ref_type} {event.ref_name}{commit_note}）\n"
            f"Build #{build_number}…{queue_note}"
        ),
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    if queue_wait:
        return WebhookTriggerResult(
            "queued",
            f"已加入队列 Build #{build_number}（{event.ref_type} {event.ref_name}）",
            run_id=run.id,
        )

    from app.api.v1.pipeline import schedule_pipeline_run

    schedule_pipeline_run(run.id)
    return WebhookTriggerResult(
        "triggered",
        f"已触发 Build #{build_number}（{event.ref_type} {event.ref_name}）",
        run_id=run.id,
    )


def handle_git_webhook(
    db: Session,
    *,
    token: str,
    body: bytes,
    headers: dict[str, str],
) -> WebhookTriggerResult:
    env = resolve_env_by_webhook_token(db, token)
    if not env:
        raise HTTPException(status_code=404, detail="Webhook 不存在或未启用")

    secret = read_webhook_secret(env)
    if secret and not verify_webhook_signature(body=body, headers=headers, secret=secret):
        raise HTTPException(status_code=403, detail="Webhook 签名校验失败")

    try:
        payload = json.loads(body.decode("utf-8") if body else "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Webhook 请求体不是合法 JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook 请求体格式无效")

    event = parse_push_event(payload, headers)
    if not event:
        return WebhookTriggerResult("ignored", "非 Push 事件或无需处理")

    return trigger_pipeline_from_webhook(db, env, event, payload=payload)
