"""定时作业：Cron 解析与调度执行。"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import JobSchedule, User
from app.services.job_dispatch_service import JobDispatchError, create_and_dispatch_job

logger = logging.getLogger(__name__)

_stop = threading.Event()
_thread: threading.Thread | None = None

DEFAULT_TIMEZONE = "Asia/Shanghai"


def validate_cron_expression(expression: str) -> str:
    expr = " ".join(expression.strip().split())
    parts = expr.split()
    if len(parts) != 5:
        raise ValueError("Cron 表达式须为 5 段：分 时 日 月 周")
    if not croniter.is_valid(expr):
        raise ValueError("Cron 表达式无效")
    return expr


def validate_timezone(tz_name: str) -> str:
    name = (tz_name or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"无效时区: {name}") from exc
    return name


def compute_next_run(
    cron_expression: str,
    tz_name: str,
    *,
    after: datetime | None = None,
) -> datetime:
    expr = validate_cron_expression(cron_expression)
    tz = ZoneInfo(validate_timezone(tz_name))
    base = after or datetime.now(tz)
    if base.tzinfo is None:
        base = base.replace(tzinfo=tz)
    else:
        base = base.astimezone(tz)
    next_local = croniter(expr, base).get_next(datetime)
    if next_local.tzinfo is None:
        next_local = next_local.replace(tzinfo=tz)
    return next_local.astimezone(timezone.utc)


def refresh_schedule_next_run(schedule: JobSchedule, *, after: datetime | None = None) -> datetime:
    nxt = compute_next_run(schedule.cron_expression, schedule.timezone, after=after)
    schedule.next_run_at = nxt
    return nxt


def trigger_schedule(db: Session, schedule: JobSchedule) -> int:
    user = db.query(User).filter(User.id == schedule.created_by, User.is_active.is_(True)).first()
    if not user:
        raise JobDispatchError("创建者账号不可用")

    run_name = f"[定时] {schedule.name}"
    run = create_and_dispatch_job(
        db,
        project_id=schedule.project_id,
        user=user,
        name=run_name,
        script=schedule.script,
        template_id=schedule.template_id,
        host_ids=list(schedule.host_ids or []),
        timeout_seconds=schedule.timeout_seconds,
        schedule_id=schedule.id,
    )
    now = datetime.now(timezone.utc)
    schedule.last_run_at = now
    schedule.last_run_status = run.status
    schedule.last_job_run_id = run.id
    refresh_schedule_next_run(schedule, after=now)
    db.commit()
    return run.id


def run_due_schedules(*, force: bool = False) -> int:
    db = SessionLocal()
    triggered = 0
    try:
        now = datetime.now(timezone.utc)
        q = db.query(JobSchedule).filter(JobSchedule.is_enabled.is_(True))
        if not force:
            q = q.filter(JobSchedule.next_run_at.isnot(None), JobSchedule.next_run_at <= now)
        schedules = q.order_by(JobSchedule.id.asc()).all()
        for schedule in schedules:
            if not force and schedule.next_run_at and schedule.next_run_at > now:
                continue
            try:
                trigger_schedule(db, schedule)
                triggered += 1
                logger.info("job schedule %s (%s) triggered", schedule.id, schedule.name)
            except JobDispatchError as exc:
                schedule.last_run_at = now
                schedule.last_run_status = "skipped"
                refresh_schedule_next_run(schedule, after=now)
                db.commit()
                logger.warning("job schedule %s skipped: %s", schedule.id, exc)
            except Exception:
                schedule.last_run_at = now
                schedule.last_run_status = "failed"
                try:
                    refresh_schedule_next_run(schedule, after=now)
                    db.commit()
                except Exception:
                    db.rollback()
                logger.exception("job schedule %s failed", schedule.id)
        return triggered
    finally:
        db.close()


def _loop() -> None:
    while not _stop.is_set():
        try:
            run_due_schedules()
        except Exception:
            logger.exception("job schedule scheduler tick failed")
        _stop.wait(30)


def start_job_schedule_scheduler() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="job-schedule-scheduler", daemon=True)
    _thread.start()
    logger.info("job schedule scheduler started")


def stop_job_schedule_scheduler() -> None:
    _stop.set()
