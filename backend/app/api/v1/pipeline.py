import asyncio
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id, get_current_user
from app.core.database import SessionLocal, get_db
from app.core.auth_cookies import read_ws_access_token
from app.core.csrf import verify_ws_csrf
from app.core.security import decode_access_token
from app.services.token_version_service import verify_token_payload_for_user
from app.middleware.permissions import require_permission
from app.core.config import settings
from app.models import App, AppEnv, ImageRegistry, PipelineRun, User
from app.schemas import (
    BuildLanguagesOut,
    GitRefsOut,
    HarborReposSearchOut,
    HarborTagsOut,
    PipelineApprovalBody,
    PipelineArtifactVersionOut,
    PipelineRejectBody,
    PipelineRollbackToVersion,
    PipelineRunDetailOut,
    PipelineRunOut,
    PipelineTrigger,
)
from app.services.auth_engine import auth_engine
from app.services.build_runner_service import LANGUAGE_VERSIONS, detect_platform
from app.services.git_service import list_remote_refs, resolve_git_auth
from app.services.ref_filter import assert_name_allowed, filter_names
from app.services.harbor_service import harbor_service
from app.services.registry_service import RegistryServiceError, registry_service
from app.services.approval_rate_limit import (
    clear_approval_failures,
    is_approval_allowed,
    record_approval_failure,
)
from app.services.pipeline_build_number import next_build_number, resolve_run_build_number
from app.services.pipeline_approval import (
    PipelineApprovalError,
    assign_verification_code,
    ensure_approval_ready,
    env_requires_approval,
    send_approval_webhook,
    verify_run_approval_code,
)
from app.services.pipeline_artifact_service import build_rollback_run, list_artifact_versions
from app.services.pipeline_result_notify import notify_pipeline_result
from app.services.pipeline_run_control import stop_run_build
from app.services.pipeline_service import pipeline_service, prune_all_pipeline_runs, prune_pipeline_runs
from app.services.celery_status_service import resolve_pipeline_dispatch_mode
from app.services.redis_lock import is_pipeline_locked, pipeline_lock, release_pipeline_lock
from app.services.ws_manager import pipeline_ws_manager
from app.services.audit_service import client_ip, record_audit

router = APIRouter(prefix="/pipeline", tags=["发布流水线"])


_TERMINAL_RUN_STATUSES = ("success", "failed", "rolled_back", "rejected")


def _require_project_pipeline_access(db: Session, user: User, project_id: int) -> None:
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")


def _require_run_view(db: Session, user: User, run: PipelineRun) -> None:
    _require_project_pipeline_access(db, user, run.project_id)
    if user.is_superuser:
        return
    if not auth_engine.has_app_scope(db, user, run.app_id):
        raise HTTPException(status_code=403, detail="无权查看该应用的流水线")


def _require_run_deploy(db: Session, user: User, run: PipelineRun) -> None:
    _require_project_pipeline_access(db, user, run.project_id)
    if user.is_superuser:
        return
    if not auth_engine.has_app_scope(db, user, run.app_id):
        raise HTTPException(status_code=403, detail="无权操作该应用的流水线")


def _filter_viewable_runs(db: Session, user: User, runs: list[PipelineRun]) -> list[PipelineRun]:
    if user.is_superuser:
        return runs
    return [r for r in runs if auth_engine.has_app_scope(db, user, r.app_id)]


def _prune_after_run(db: Session, run_id: int) -> None:
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
    if not run or run.status not in _TERMINAL_RUN_STATUSES:
        return
    if prune_pipeline_runs(db, run.app_env_id):
        db.commit()


def _dispatch_pipeline(run_id: int) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            return
        try:
            with pipeline_lock(run.project_id, run.app_id):
                run.status = "running"
                db.commit()
                pipeline_service.run_pipeline(db, run)
        except Exception as exc:
            run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
            if run and run.status not in ("success", "failed"):
                run.status = "failed"
                run.current_step = run.current_step or "rollback"
                prefix = run.logs or ""
                run.logs = f"{prefix}\nERROR: {exc}".strip()
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
        _prune_after_run(db, run_id)
        notify_pipeline_result(run_id)
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if run:
            from app.services.pipeline_queue_service import dispatch_next_queued_run

            dispatch_next_queued_run(db, run.project_id, run.app_id)
    finally:
        db.close()


def _dispatch_manual_rollback(run_id: int) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            return
        try:
            with pipeline_lock(run.project_id, run.app_id):
                pipeline_service.manual_rollback(db, run)
        except Exception as exc:
            run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
            if run and run.status not in ("rolled_back",):
                run.status = "failed"
                run.current_step = "rollback"
                prefix = run.logs or ""
                run.logs = f"{prefix}\nERROR: {exc}".strip()
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
        notify_pipeline_result(run_id)
    finally:
        db.close()


def _append_run_log(run_id: int, message: str) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            return
        prefix = run.logs or ""
        run.logs = f"{prefix}\n{message}".strip()
        db.commit()
    finally:
        db.close()


def _cancel_stale_dispatch_runs(db: Session, project_id: int, app_id: int) -> None:
    """取消未真正开始执行的 pending/queued 任务，避免阻塞新发布。"""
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


def _mark_run_queued(run_id: int) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if run and run.status == "pending":
            run.status = "queued"
            db.commit()
    finally:
        db.close()


def _fail_dispatch(run_id: int, message: str) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            return
        run.status = "failed"
        run.finished_at = datetime.now(timezone.utc)
        prefix = run.logs or ""
        run.logs = f"{prefix}\nERROR: {message}".strip()
        db.commit()
        release_pipeline_lock(run.project_id, run.app_id)
        notify_pipeline_result(run_id)
        from app.services.pipeline_queue_service import dispatch_next_queued_run

        dispatch_next_queued_run(db, run.project_id, run.app_id)
    finally:
        db.close()


def _dispatch_run_async(run_id: int, prefer_celery: bool) -> None:
    if prefer_celery:
        try:
            from app.tasks.celery_app import apply_celery_config
            from app.tasks.pipeline_tasks import run_pipeline_task

            apply_celery_config()
            async_result = run_pipeline_task.delay(run_id)
            _mark_run_queued(run_id)
            _append_run_log(
                run_id,
                f"已通过 Celery 投递，任务 ID {async_result.id}，等待 Worker 执行…",
            )
            return
        except Exception as exc:
            db = SessionLocal()
            try:
                mode, _ = resolve_pipeline_dispatch_mode(db)
            finally:
                db.close()
            if mode == "local":
                _append_run_log(run_id, f"Celery 投递失败，改用本地线程执行: {exc}")
            else:
                _fail_dispatch(run_id, f"Celery 投递失败: {exc}")
                return
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if run and run.status == "queued":
            run.status = "pending"
            db.commit()
    finally:
        db.close()
    _dispatch_pipeline(run_id)


def schedule_pipeline_run(run_id: int) -> None:
    """在 API 响应返回后再启动发布，避免与请求内 DB 会话争用 SQLite 锁。"""
    threading.Thread(target=_begin_pipeline_run_auto, args=(run_id,), daemon=True).start()


def _begin_pipeline_run_auto(run_id: int) -> None:
    db = SessionLocal()
    try:
        mode, log = resolve_pipeline_dispatch_mode(db)
    finally:
        db.close()
    if log:
        _append_run_log(run_id, log)
    if mode == "fail":
        _fail_dispatch(run_id, log or "Celery 不可用")
        return
    _begin_pipeline_run(run_id, prefer_celery=(mode == "celery"))


def _begin_pipeline_run(run_id: int, prefer_celery: bool) -> None:
    db = SessionLocal()
    try:
        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            return
        run.status = "pending"
        db.commit()
    finally:
        db.close()
    _dispatch_run_async(run_id, prefer_celery)


def recover_stale_pipeline_runs() -> None:
    """启动时补跑卡在 queued/pending 的任务，并将超时仍在 running 的标记失败。"""

    def _work() -> None:
        db = SessionLocal()
        try:
            from datetime import timedelta

            ttl = 1800
            try:
                from app.services.redis_lock import _lock_ttl

                ttl = _lock_ttl()
            except Exception:
                pass
            cutoff = datetime.now(timezone.utc) - timedelta(seconds=max(ttl, 300))
            stale_running = (
                db.query(PipelineRun)
                .filter(
                    PipelineRun.status == "running",
                    PipelineRun.created_at < cutoff,
                )
                .all()
            )
            for run in stale_running:
                run.status = "failed"
                run.finished_at = datetime.now(timezone.utc)
                run.logs = (
                    (run.logs or "")
                    + "\n发布超时：任务执行时间过长，已自动标记失败。若进程仍占用资源，请 restart celery 或 docker kill 编译容器。"
                ).strip()
                release_pipeline_lock(run.project_id, run.app_id)
            if stale_running:
                db.commit()

            runs = (
                db.query(PipelineRun)
                .filter(
                    PipelineRun.status.in_(("queued", "pending")),
                    PipelineRun.current_step.is_(None),
                )
                .order_by(PipelineRun.id.asc())
                .all()
            )
            if not runs:
                return
            mode, _ = resolve_pipeline_dispatch_mode(db)
            prefer_celery = mode == "celery"
            from app.services.pipeline_queue_service import dispatch_next_queued_run

            webhook_apps: set[tuple[int, int]] = set()
            for run in runs:
                if (getattr(run, "trigger_source", None) or "") == "webhook" and run.status == "queued":
                    webhook_apps.add((run.project_id, run.app_id))
            for project_id, app_id in webhook_apps:
                dispatch_next_queued_run(db, project_id, app_id)
            for run in runs:
                if (getattr(run, "trigger_source", None) or "") == "webhook" and run.status == "queued":
                    continue
                if mode == "fail":
                    _fail_dispatch(run.id, "启动恢复：Celery 不可用")
                    continue
                threading.Thread(
                    target=_dispatch_run_async,
                    args=(run.id, prefer_celery),
                    daemon=True,
                ).start()
        finally:
            db.close()

    threading.Thread(target=_work, daemon=True).start()


def recover_queued_runs() -> None:
    recover_stale_pipeline_runs()


def _utc_dt(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _elapsed_seconds(run: PipelineRun) -> int:
    start = _utc_dt(run.created_at)
    if not start:
        return 0
    end = _utc_dt(run.finished_at) or datetime.now(timezone.utc)
    return max(0, int((end - start).total_seconds()))


def _iso_utc(dt: datetime | None) -> str | None:
    u = _utc_dt(dt)
    if u is None:
        return None
    return u.isoformat().replace("+00:00", "Z")


def _next_build_number(db: Session, app_env_id: int) -> int:
    return next_build_number(db, app_env_id)


def _run_out(db: Session, run: PipelineRun, *, include_logs: bool = False) -> PipelineRunOut | PipelineRunDetailOut:
    build_number = resolve_run_build_number(db, run, persist=True)
    app = db.query(App).filter(App.id == run.app_id).first()
    env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
    user = db.query(User).filter(User.id == run.triggered_by).first()
    approver = db.query(User).filter(User.id == run.approved_by).first() if run.approved_by else None
    deploy_type = (getattr(run, "deploy_type", None) or "docker").strip().lower()
    base = {
        "id": run.id,
        "project_id": run.project_id,
        "app_id": run.app_id,
        "app_env_id": run.app_env_id,
        "image_tag": run.image_tag,
        "deploy_type": getattr(run, "deploy_type", None) or "docker",
        "git_ref_type": getattr(run, "git_ref_type", None),
        "build_number": build_number,
        "build_id": getattr(run, "build_id", None),
        "publish_target": getattr(run, "publish_target", None),
        "artifact_type": getattr(run, "artifact_type", None),
        "git_commit_sha": getattr(run, "git_commit_sha", None),
        "trigger_source": getattr(run, "trigger_source", None) or "manual",
        "resolved_image_ref": getattr(run, "resolved_image_ref", None),
        "artifact_path": getattr(run, "artifact_path", None),
        "rollback_source_run_id": getattr(run, "rollback_source_run_id", None),
        "status": run.status,
        "current_step": run.current_step,
        "created_at": _utc_dt(run.created_at),
        "finished_at": _utc_dt(run.finished_at),
        "app_name": app.name if app else None,
        "env_name": env.env_name if env else None,
        "image_repo": env.image_repo if env and deploy_type == "docker" else None,
        "git_repo_url": env.git_repo_url if env and deploy_type == "git" else None,
        "triggered_by_username": user.username if user else None,
        "approved_by_username": approver.username if approver else None,
        "approved_at": _utc_dt(run.approved_at),
        "approval_comment": run.approval_comment,
        "elapsed_seconds": _elapsed_seconds(run),
    }
    if include_logs:
        return PipelineRunDetailOut(**base, logs=run.logs)
    return PipelineRunOut(**base)


def _run_detail(db: Session, run: PipelineRun) -> PipelineRunDetailOut:
    return _run_out(db, run, include_logs=True)  # type: ignore[return-value]


@router.get("/build/languages", response_model=BuildLanguagesOut)
def list_build_languages(
    _: User = Depends(require_permission("app:view")),
):
    return BuildLanguagesOut(platform=detect_platform(), languages=LANGUAGE_VERSIONS)


@router.get("/git/refs", response_model=GitRefsOut)
def list_git_refs(
    app_env_id: int = Query(...),
    project_id: int = Query(...),
    q: str | None = Query(default=None, description="按名称关键字过滤"),
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:deploy")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    env = db.query(AppEnv).filter(AppEnv.id == app_env_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="任务不存在")
    app = db.query(App).filter(App.id == env.app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不属于当前项目")
    if not auth_engine.has_app_scope(db, user, app.id):
        raise HTTPException(status_code=403, detail="无权访问该应用")
    repo_url = (env.git_repo_url or "").strip()
    if not repo_url:
        raise HTTPException(status_code=400, detail="任务未配置 Git 仓库地址")
    auth = resolve_git_auth(db, getattr(env, "git_registry_id", None))
    refs = list_remote_refs(
        repo_url,
        username=auth.username if auth else None,
        password=auth.password if auth else None,
    )
    ref_mode = (getattr(env, "git_ref_mode", None) or "both").strip().lower()
    if ref_mode == "tag":
        refs = [item for item in refs if item.ref_type == "tag"]
    elif ref_mode == "branch":
        refs = [item for item in refs if item.ref_type == "branch"]
    git_filter = getattr(env, "git_ref_filter", None)
    if git_filter:
        allowed = set(filter_names([item.name for item in refs], git_filter))
        refs = [item for item in refs if item.name in allowed]
    if q := (q or "").strip():
        q_lower = q.lower()
        refs = [item for item in refs if q_lower in item.name.lower()]
    return GitRefsOut(
        repo_url=repo_url,
        refs=[{"name": item.name, "ref_type": item.ref_type} for item in refs],
    )


@router.get("/harbor/tags", response_model=HarborTagsOut)
def list_harbor_tags(
    image_repo: str = Query(..., min_length=1),
    registry_id: int | None = Query(default=None),
    app_env_id: int | None = Query(default=None),
    q: str | None = Query(default=None, description="按名称关键字过滤"),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: User = Depends(require_permission("pipeline:deploy")),
):
    regs = (
        db.query(ImageRegistry)
        .filter(ImageRegistry.is_active.is_(True), ImageRegistry.project_id == project_id)
        .all()
    )
    enabled = bool(regs) or settings.harbor_enabled
    resolved_registry_id = registry_id
    tags: list[str] = []
    if registry_id is not None:
        reg = (
            db.query(ImageRegistry)
            .filter(
                ImageRegistry.id == registry_id,
                ImageRegistry.project_id == project_id,
                ImageRegistry.is_active.is_(True),
            )
            .first()
        )
        if not reg:
            raise HTTPException(status_code=404, detail="仓库密钥不存在或不属于当前项目")
    try:
        tags, resolved_registry_id = registry_service.list_tags_any(regs, image_repo, registry_id)
    except RegistryServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not tags and settings.harbor_enabled and not registry_id:
        try:
            tags = harbor_service.list_tags(image_repo)
            enabled = True
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Harbor 查询失败: {exc}") from exc
    if app_env_id is not None:
        env = db.query(AppEnv).filter(AppEnv.id == app_env_id).first()
        if env:
            tag_filter = getattr(env, "image_tag_filter", None)
            if tag_filter:
                tags = filter_names(tags, tag_filter)
    if q := (q or "").strip():
        q_lower = q.lower()
        tags = [t for t in tags if q_lower in t.lower()]
    return HarborTagsOut(
        image_repo=image_repo,
        tags=tags,
        harbor_enabled=enabled,
        registry_id=resolved_registry_id,
    )


@router.get("/harbor/repos", response_model=HarborReposSearchOut)
def search_harbor_repos(
    q: str = Query(..., min_length=1),
    limit: int = Query(default=30, ge=1, le=100),
    registry_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: User = Depends(require_permission("app:view")),
):
    results: list[dict] = []
    if registry_id:
        reg = (
            db.query(ImageRegistry)
            .filter(
                ImageRegistry.id == registry_id,
                ImageRegistry.project_id == project_id,
                ImageRegistry.is_active.is_(True),
            )
            .first()
        )
        if not reg:
            raise HTTPException(status_code=404, detail="仓库密钥不存在或不属于当前项目")
        try:
            results = registry_service.search_repositories(reg, q, limit=limit)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        regs = (
            db.query(ImageRegistry)
            .filter(ImageRegistry.is_active.is_(True), ImageRegistry.project_id == project_id)
            .all()
        )
        results = registry_service.search_all(regs, q, limit=limit)
        if not results:
            results = registry_service.legacy_harbor_search(q, limit=limit)
    return HarborReposSearchOut(
        keyword=q,
        harbor_enabled=bool(results) or settings.harbor_enabled,
        repositories=[
            {
                "image_repo": item["image_repo"],
                "project": item["image_repo"].split("/")[0],
                "name": item["image_repo"].split("/", 1)[-1],
            }
            for item in results
        ],
    )


@router.get("/runs", response_model=list[PipelineRunOut])
def list_runs(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:view")),
):
    _require_project_pipeline_access(db, user, project_id)
    runs = (
        db.query(PipelineRun)
        .filter(PipelineRun.project_id == project_id)
        .order_by(PipelineRun.id.desc())
        .limit(50)
        .all()
    )
    viewable = _filter_viewable_runs(db, user, runs)
    result = [_run_out(db, run) for run in viewable]
    db.commit()
    return result


@router.get("/runs/{run_id}", response_model=PipelineRunDetailOut)
def get_run(
    run_id: int,
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:view")),
):
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id, PipelineRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _require_run_view(db, user, run)
    return _run_detail(db, run)


@router.post("/trigger", response_model=PipelineRunDetailOut, status_code=status.HTTP_201_CREATED)
def trigger_pipeline(
    body: PipelineTrigger,
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:deploy")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    env = db.query(AppEnv).filter(AppEnv.id == body.app_env_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="环境不存在")
    app = db.query(App).filter(App.id == env.app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不属于当前项目")
    if not auth_engine.has_app_scope(db, user, app.id):
        raise HTTPException(status_code=403, detail="无权访问该应用")
    deploy_type = (getattr(env, "deploy_type", None) or "docker").strip().lower()
    if deploy_type == "git":
        if not (env.git_repo_url or "").strip():
            raise HTTPException(status_code=400, detail="任务未配置 Git 仓库地址")
        ref_type = (body.git_ref_type or "").strip().lower()
        if ref_type not in ("tag", "branch"):
            raise HTTPException(status_code=400, detail="请选择 Git Tag 或分支")
        ref_mode = (getattr(env, "git_ref_mode", None) or "both").strip().lower()
        if ref_mode == "tag" and ref_type != "tag":
            raise HTTPException(status_code=400, detail="该任务仅允许 Tag 发布")
        if ref_mode == "branch" and ref_type != "branch":
            raise HTTPException(status_code=400, detail="该任务仅允许分支发布")
        if not (body.image_tag or "").strip():
            raise HTTPException(status_code=400, detail="请选择 Git Tag 或分支")
        try:
            assert_name_allowed(
                body.image_tag.strip(),
                getattr(env, "git_ref_filter", None),
                label="Git 引用",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        publish_target = (getattr(env, "publish_target", None) or "remote").strip().lower()
        if publish_target == "remote":
            from app.services.app_env_service import resolve_env_hosts

            if not resolve_env_hosts(db, env):
                raise HTTPException(status_code=400, detail="远程发布需绑定 CMDB 子目录或宿主机")
    elif not env.image_repo:
        raise HTTPException(status_code=400, detail="任务未配置镜像仓库")
    else:
        if not (body.image_tag or "").strip():
            raise HTTPException(status_code=400, detail="请选择镜像版本")
        try:
            assert_name_allowed(
                body.image_tag.strip(),
                getattr(env, "image_tag_filter", None),
                label="镜像 Tag",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if is_pipeline_locked(project_id, app.id):
        raise HTTPException(status_code=409, detail="该应用正在发布中，请稍后再试")

    _cancel_stale_dispatch_runs(db, project_id, app.id)

    active = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_id == app.id,
            PipelineRun.status.in_(("pending", "queued", "running")),
        )
        .first()
    )
    if active:
        raise HTTPException(
            status_code=409,
            detail=f"该应用有进行中的发布 #{active.id}（{active.status}），请等待完成或刷新页面",
        )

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
        raise HTTPException(status_code=409, detail="该任务环境已有待审批的发布单，请先处理")

    # 镜像 Tag 已在加载列表时校验；触发时不再重复请求仓库，避免接口超时。
    try:
        ensure_approval_ready(db, env)
    except PipelineApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    needs_approval = env_requires_approval(env)
    build_number = _next_build_number(db, env.id)
    build_id = str(build_number) if deploy_type == "git" else None
    run = PipelineRun(
        project_id=project_id,
        app_id=app.id,
        app_env_id=env.id,
        image_tag=body.image_tag,
        deploy_type=deploy_type,
        git_ref_type=body.git_ref_type if deploy_type == "git" else None,
        build_number=build_number,
        build_id=build_id,
        publish_target=(getattr(env, "publish_target", None) or "remote") if deploy_type == "git" else None,
        status="pending_approval" if needs_approval else "pending",
        trigger_source="manual",
        triggered_by=user.id,
        logs=(
            f"已提交发布申请，Build #{build_number}，正在发送审批验证码…\n"
            if needs_approval
            else f"已提交发布任务，Build #{build_number}…\n"
        ),
    )
    db.add(run)
    db.flush()

    if needs_approval:
        try:
            code = assign_verification_code(db, run)
            send_approval_webhook(db, run, code)
            run.logs = "已提交发布申请，验证码已通过 Webhook 发送，请输入验证码完成审批\n"
            db.commit()
        except PipelineApprovalError as exc:
            db.rollback()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        db.commit()
    db.refresh(run)
    record_audit(
        db,
        user_id=user.id,
        action="pipeline:trigger",
        project_id=project_id,
        resource_type="pipeline_run",
        resource_id=str(run.id),
        detail={
            "run_id": run.id,
            "app_id": app.id,
            "app_env_id": env.id,
            "app_name": app.name,
            "env_name": env.env_name,
            "image_tag": body.image_tag,
            "build_number": build_number,
            "needs_approval": needs_approval,
        },
        ip_address=client_ip(request),
        actor_username=user.username,
    )
    detail = _run_detail(db, run)
    if not needs_approval:
        schedule_pipeline_run(run.id)
    return detail


@router.get("/artifact-versions", response_model=list[PipelineArtifactVersionOut])
def get_artifact_versions(
    app_env_id: int,
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:view")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    env = db.query(AppEnv).filter(AppEnv.id == app_env_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="任务环境不存在")
    app = db.query(App).filter(App.id == env.app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不属于当前项目")
    if not auth_engine.has_app_scope(db, user, app.id):
        raise HTTPException(status_code=403, detail="无权访问该应用")
    items = list_artifact_versions(db, project_id, app_env_id)
    return [PipelineArtifactVersionOut(**item) for item in items]


@router.post("/rollback-to-version", response_model=PipelineRunDetailOut, status_code=status.HTTP_201_CREATED)
def rollback_to_version(
    body: PipelineRollbackToVersion,
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:deploy")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    env = db.query(AppEnv).filter(AppEnv.id == body.app_env_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="任务环境不存在")
    app = db.query(App).filter(App.id == env.app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不属于当前项目")
    if not auth_engine.has_app_scope(db, user, app.id):
        raise HTTPException(status_code=403, detail="无权访问该应用")

    target = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.id == body.target_run_id,
            PipelineRun.project_id == project_id,
            PipelineRun.app_env_id == body.app_env_id,
            PipelineRun.status == "success",
        )
        .first()
    )
    if not target:
        raise HTTPException(status_code=404, detail="目标版本不存在或不可回滚")

    if is_pipeline_locked(project_id, app.id):
        raise HTTPException(status_code=409, detail="该应用正在发布中，请稍后再试")

    _cancel_stale_dispatch_runs(db, project_id, app.id)

    active = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_id == app.id,
            PipelineRun.status.in_(("pending", "queued", "running")),
        )
        .first()
    )
    if active:
        raise HTTPException(status_code=409, detail=f"该应用有进行中的发布 #{active.id}，请稍后再试")

    build_number = _next_build_number(db, env.id)
    run = build_rollback_run(
        db,
        project_id=project_id,
        target=target,
        user_id=user.id,
        next_build_number=build_number,
    )
    db.commit()
    db.refresh(run)
    detail = _run_detail(db, run)
    schedule_pipeline_run(run.id)
    return detail


@router.post("/runs/{run_id}/resend-approval-code", response_model=PipelineRunDetailOut)
def resend_approval_code(
    run_id: int,
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:deploy")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id, PipelineRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _require_run_deploy(db, user, run)
    if run.status != "pending_approval":
        raise HTTPException(status_code=409, detail="该发布单不在待审批状态")
    try:
        code = assign_verification_code(db, run)
        send_approval_webhook(db, run, code)
        run.logs = (run.logs or "") + "\n已重新生成验证码并通过 Webhook 发送"
        db.commit()
    except PipelineApprovalError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.refresh(run)
    return _run_detail(db, run)


@router.post("/runs/{run_id}/approve", response_model=PipelineRunDetailOut)
def approve_pipeline(
    run_id: int,
    project_id: int,
    body: PipelineApprovalBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:approve")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id, PipelineRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _require_run_view(db, user, run)
    if run.status != "pending_approval":
        raise HTTPException(status_code=409, detail="该发布单不在待审批状态")
    ip = client_ip(request)
    if not is_approval_allowed(run_id, user.id, ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="验证码尝试过多，请稍后再试",
        )
    try:
        verify_run_approval_code(run, body.verification_code)
    except PipelineApprovalError as exc:
        record_approval_failure(run_id, user.id, ip)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    clear_approval_failures(run_id, user.id, ip)
    if is_pipeline_locked(project_id, run.app_id):
        raise HTTPException(status_code=409, detail="该应用正在发布中，请稍后再试")

    run.approved_by = user.id
    run.approved_at = datetime.now(timezone.utc)
    run.approval_comment = body.comment
    run.approval_code_hash = None
    run.approval_code_expires_at = None
    note = body.comment.strip() if body.comment else ""
    run.logs = (run.logs or "") + f"\n验证码校验通过 · 审批人 {user.username}"
    if note:
        run.logs += f" · {note}"
    record_audit(
        db,
        user_id=user.id,
        action="pipeline:approve",
        project_id=project_id,
        resource_type="pipeline_run",
        resource_id=str(run.id),
        detail={"run_id": run.id, "comment": note or None},
        actor_username=user.username,
        commit=False,
    )
    db.commit()
    db.refresh(run)
    detail = _run_detail(db, run)
    schedule_pipeline_run(run.id)
    return detail


@router.post("/runs/{run_id}/reject", response_model=PipelineRunDetailOut)
def reject_pipeline(
    run_id: int,
    project_id: int,
    body: PipelineRejectBody,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:approve")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id, PipelineRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _require_run_view(db, user, run)
    if run.status != "pending_approval":
        raise HTTPException(status_code=409, detail="该发布单不在待审批状态")

    run.status = "rejected"
    run.approved_by = user.id
    run.approved_at = datetime.now(timezone.utc)
    run.approval_comment = body.comment
    run.approval_code_hash = None
    run.approval_code_expires_at = None
    run.finished_at = datetime.now(timezone.utc)
    reason = body.comment.strip() if body.comment else "无"
    run.logs = (run.logs or "") + f"\n审批驳回 · 审批人 {user.username} · 原因：{reason}"
    record_audit(
        db,
        user_id=user.id,
        action="pipeline:reject",
        project_id=project_id,
        resource_type="pipeline_run",
        resource_id=str(run.id),
        detail={"run_id": run.id, "reason": reason},
        actor_username=user.username,
        commit=False,
    )
    db.commit()
    _prune_after_run(db, run_id)
    notify_pipeline_result(run_id)
    db.refresh(run)
    return _run_detail(db, run)


@router.post("/runs/{run_id}/rollback", response_model=PipelineRunDetailOut)
def rollback_pipeline(
    run_id: int,
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:deploy")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id, PipelineRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _require_run_deploy(db, user, run)
    if run.status in ("pending", "queued", "running", "pending_approval"):
        raise HTTPException(status_code=409, detail="发布任务执行中或未审批，无法回滚")
    if run.status == "rolled_back":
        raise HTTPException(status_code=409, detail="该发布已回滚")
    if is_pipeline_locked(project_id, run.app_id):
        raise HTTPException(status_code=409, detail="该应用正在执行操作，请稍后再试")

    threading.Thread(target=_dispatch_manual_rollback, args=(run.id,), daemon=True).start()
    run.status = "running"
    run.current_step = "rollback"
    record_audit(
        db,
        user_id=user.id,
        action="pipeline:rollback",
        project_id=project_id,
        resource_type="pipeline_run",
        resource_id=str(run.id),
        detail={"run_id": run.id},
        actor_username=user.username,
        commit=False,
    )
    db.commit()
    return _run_detail(db, run)


@router.post("/runs/{run_id}/cancel", response_model=PipelineRunDetailOut)
def cancel_pipeline(
    run_id: int,
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("pipeline:deploy")),
):
    if not auth_engine.can_access_project(db, user, project_id, "access"):
        raise HTTPException(status_code=403, detail="无权访问该项目")
    run = db.query(PipelineRun).filter(PipelineRun.id == run_id, PipelineRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="发布记录不存在")
    _require_run_deploy(db, user, run)
    if run.status not in ("pending", "queued", "running", "pending_approval"):
        raise HTTPException(status_code=409, detail="当前状态不可取消")

    release_pipeline_lock(project_id, run.app_id)
    stop_notes = stop_run_build(run_id)
    run.status = "failed"
    run.finished_at = datetime.now(timezone.utc)
    cancel_log = f"\n已取消 · 操作人 {user.username}"
    if stop_notes:
        cancel_log += "\n" + "\n".join(stop_notes)
    run.logs = ((run.logs or "") + cancel_log).strip()
    record_audit(
        db,
        user_id=user.id,
        action="pipeline:cancel",
        project_id=project_id,
        resource_type="pipeline_run",
        resource_id=str(run.id),
        detail={"run_id": run.id},
        actor_username=user.username,
        commit=False,
    )
    db.commit()
    _prune_after_run(db, run_id)
    notify_pipeline_result(run_id)
    from app.services.pipeline_queue_service import dispatch_next_queued_run

    dispatch_next_queued_run(db, project_id, run.app_id)
    db.refresh(run)
    return _run_detail(db, run)


@router.websocket("/ws/{run_id}")
async def pipeline_websocket(
    websocket: WebSocket,
    run_id: int,
):
    await websocket.accept()
    if not verify_ws_csrf(websocket):
        await websocket.close(code=4403)
        return
    access_token = read_ws_access_token(websocket)
    if not access_token:
        await websocket.close(code=4401)
        return
    payload = decode_access_token(access_token)
    if not payload or "sub" not in payload:
        await websocket.close(code=4401)
        return

    db = SessionLocal()
    try:
        from app.models import Role

        from sqlalchemy.orm import joinedload

        from app.models import User as UserModel

        user = (
            db.query(UserModel)
            .options(joinedload(UserModel.roles).joinedload(Role.permissions))
            .filter(UserModel.id == int(payload["sub"]), UserModel.is_active.is_(True))
            .first()
        )
        if not user or not verify_token_payload_for_user(payload, user):
            await websocket.close(code=4401)
            return

        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            await websocket.close(code=4404)
            return
        if not auth_engine.can_access_project(db, user, run.project_id, "access"):
            await websocket.close(code=4403)
            return
        if not user.is_superuser and not auth_engine.has_func_permission(user, "pipeline:view"):
            await websocket.close(code=4403)
            return
        if not user.is_superuser and not auth_engine.has_app_scope(db, user, run.app_id):
            await websocket.close(code=4403)
            return
    finally:
        db.close()

    await pipeline_ws_manager.connect(run_id, websocket)
    last_logs = ""
    last_status = ""
    last_step = ""
    try:
        while True:
            db = SessionLocal()
            try:
                run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
                if not run:
                    break
                data = {
                    "id": run.id,
                    "status": run.status,
                    "current_step": run.current_step,
                    "logs": run.logs or "",
                    "finished_at": _iso_utc(run.finished_at),
                    "elapsed_seconds": _elapsed_seconds(run),
                }
                step = run.current_step or ""
                if (
                    data["logs"] != last_logs
                    or run.status != last_status
                    or step != last_step
                    or run.status in ("success", "failed", "rolled_back", "rejected")
                ):
                    try:
                        await websocket.send_json({"event": "update", "data": data})
                    except Exception:
                        break
                    last_logs = data["logs"]
                    last_status = run.status
                    last_step = step
                if run.status in ("success", "failed", "rolled_back", "rejected"):
                    break
            finally:
                db.close()
            await asyncio.sleep(0.4)
    except WebSocketDisconnect:
        pass
    finally:
        await pipeline_ws_manager.disconnect(run_id, websocket)
