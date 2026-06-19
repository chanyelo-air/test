"""发布排队：Webhook 触发在应用忙时排队，完成后自动调度下一项。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import PipelineRun

_BLOCKING_STATUSES = ("pending", "running", "pending_approval")
_WEBHOOK_QUEUE_STATUS = "queued"
_TRIGGER_WEBHOOK = "webhook"


def has_blocking_pipeline_run(db: Session, project_id: int, app_id: int) -> bool:
    return (
        db.query(PipelineRun.id)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_id == app_id,
            PipelineRun.status.in_(_BLOCKING_STATUSES),
        )
        .first()
        is not None
    )


def should_queue_webhook_run(db: Session, project_id: int, app_id: int) -> bool:
    if has_blocking_pipeline_run(db, project_id, app_id):
        return True
    return (
        db.query(PipelineRun.id)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_id == app_id,
            PipelineRun.status == _WEBHOOK_QUEUE_STATUS,
            PipelineRun.trigger_source == _TRIGGER_WEBHOOK,
        )
        .first()
        is not None
    )


def is_duplicate_webhook_commit(db: Session, app_env_id: int, commit_sha: str | None) -> PipelineRun | None:
    sha = (commit_sha or "").strip()
    if not sha:
        return None
    return (
        db.query(PipelineRun)
        .filter(
            PipelineRun.app_env_id == app_env_id,
            PipelineRun.git_commit_sha == sha,
            PipelineRun.status.in_(("pending", "queued", "running", "pending_approval", "success")),
        )
        .order_by(PipelineRun.id.desc())
        .first()
    )


def dispatch_next_queued_run(db: Session, project_id: int, app_id: int) -> int | None:
    """当前无阻塞任务时，启动最早一条 Webhook 排队记录。"""
    if has_blocking_pipeline_run(db, project_id, app_id):
        return None
    next_run = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_id == app_id,
            PipelineRun.status == _WEBHOOK_QUEUE_STATUS,
            PipelineRun.trigger_source == _TRIGGER_WEBHOOK,
        )
        .order_by(PipelineRun.id.asc())
        .first()
    )
    if not next_run:
        return None
    next_run.status = "pending"
    prefix = next_run.logs or ""
    next_run.logs = f"{prefix}\n排队结束，开始执行 Build #{next_run.build_number}…".strip()
    db.commit()
    from app.api.v1.pipeline import schedule_pipeline_run

    schedule_pipeline_run(next_run.id)
    return next_run.id
