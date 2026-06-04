"""批量作业创建与投递（手动触发与定时任务共用）。"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models import Host, JobHostResult, JobRun, JobTemplate, User
from app.services.auth_engine import auth_engine
from app.services.redis_lock import celery_available
from app.services.terminal_guard import check_script_dangerous


class JobDispatchError(ValueError):
    """作业无法创建或投递。"""


def resolve_job_payload(
    db: Session,
    *,
    project_id: int,
    user: User,
    name: str | None,
    script: str | None,
    template_id: int | None,
    host_ids: list[int],
    timeout_seconds: int | None,
) -> tuple[str, str, int | None, int, list[int]]:
    resolved_script = script
    resolved_timeout = timeout_seconds or 120
    resolved_name = name
    resolved_template_id = template_id

    if template_id:
        tpl = (
            db.query(JobTemplate)
            .filter(JobTemplate.id == template_id, JobTemplate.project_id == project_id)
            .first()
        )
        if not tpl:
            raise JobDispatchError("模板不存在")
        if not user.is_superuser and not auth_engine.has_job_scope(db, user, tpl.id):
            raise JobDispatchError("无权访问该脚本")
        resolved_script = resolved_script or tpl.script
        resolved_timeout = timeout_seconds or tpl.timeout_seconds
        resolved_name = resolved_name or tpl.name

    if not resolved_script or not resolved_script.strip():
        raise JobDispatchError("请提供脚本或选择模板")

    dangerous, rule, line_no = check_script_dangerous(resolved_script, scope="job")
    if dangerous:
        raise JobDispatchError(f"脚本第 {line_no} 行命中危险命令规则「{rule}」，已拒绝执行")

    if not resolved_name:
        resolved_name = f"作业-{datetime.now(timezone.utc).strftime('%m%d-%H%M')}"

    unique_host_ids = list(dict.fromkeys(host_ids))
    if not unique_host_ids:
        raise JobDispatchError("请选择目标主机")

    for host_id in unique_host_ids:
        ok, msg = auth_engine.triple_check(db, user, host_id=host_id, asset_action="execute_script")
        if not ok:
            raise JobDispatchError(f"主机 {host_id}: {msg}")

    hosts = db.query(Host).filter(Host.project_id == project_id, Host.id.in_(unique_host_ids)).all()
    if len(hosts) != len(unique_host_ids):
        raise JobDispatchError("部分主机不存在或不属于当前项目")
    for host in hosts:
        if not host.credential_id:
            raise JobDispatchError(f"主机 {host.name} 未绑定 SSH 凭证")

    return resolved_name, resolved_script, resolved_template_id, resolved_timeout, unique_host_ids


def create_job_run(
    db: Session,
    *,
    project_id: int,
    user: User,
    name: str | None,
    script: str | None,
    template_id: int | None,
    host_ids: list[int],
    timeout_seconds: int | None,
    schedule_id: int | None = None,
) -> JobRun:
    resolved_name, resolved_script, resolved_template_id, resolved_timeout, unique_host_ids = resolve_job_payload(
        db,
        project_id=project_id,
        user=user,
        name=name,
        script=script,
        template_id=template_id,
        host_ids=host_ids,
        timeout_seconds=timeout_seconds,
    )
    run = JobRun(
        project_id=project_id,
        name=resolved_name,
        script=resolved_script,
        template_id=resolved_template_id,
        schedule_id=schedule_id,
        host_ids=unique_host_ids,
        timeout_seconds=resolved_timeout,
        status="pending",
        triggered_by=user.id,
    )
    db.add(run)
    db.flush()
    for host_id in unique_host_ids:
        db.add(JobHostResult(job_run_id=run.id, host_id=host_id, status="pending"))
    db.commit()
    db.refresh(run)
    return run


def dispatch_job_run(db: Session, run_id: int) -> JobRun:
    run = db.query(JobRun).filter(JobRun.id == run_id).first()
    if not run:
        raise JobDispatchError("作业不存在")

    if celery_available():
        from app.tasks.job_tasks import run_job_task

        run.status = "queued"
        db.commit()
        run_job_task.delay(run.id)
        db.refresh(run)
        return run

    threading.Thread(target=_dispatch_job_sync, args=(run.id,), daemon=True).start()
    return run


def create_and_dispatch_job(
    db: Session,
    *,
    project_id: int,
    user: User,
    name: str | None,
    script: str | None,
    template_id: int | None,
    host_ids: list[int],
    timeout_seconds: int | None,
    schedule_id: int | None = None,
) -> JobRun:
    run = create_job_run(
        db,
        project_id=project_id,
        user=user,
        name=name,
        script=script,
        template_id=template_id,
        host_ids=host_ids,
        timeout_seconds=timeout_seconds,
        schedule_id=schedule_id,
    )
    return dispatch_job_run(db, run.id)


def _dispatch_job_sync(run_id: int) -> None:
    from app.core.database import SessionLocal
    from app.services.job_service import job_service

    db = SessionLocal()
    try:
        job_service.run_job(db, run_id)
    finally:
        db.close()
