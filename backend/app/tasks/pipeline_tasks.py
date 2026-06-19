from datetime import datetime, timezone

from app.core.database import SessionLocal
from app.models import NotificationType
from app.services.notification_service import create_notification
from app.services.pipeline_result_notify import notify_pipeline_result
from app.services.pipeline_service import pipeline_service, prune_pipeline_runs
from app.services.redis_lock import pipeline_lock
from app.tasks.celery_app import celery_app

_TERMINAL_STATUSES = ("success", "failed", "rolled_back", "rejected")


@celery_app.task(name="opsplatform.run_pipeline", bind=True, max_retries=0)
def run_pipeline_task(self, run_id: int) -> dict:
    db = SessionLocal()
    result: dict = {"error": "run not found"}
    try:
        from app.models import App, AppEnv, PipelineRun

        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if not run:
            return result
        try:
            with pipeline_lock(run.project_id, run.app_id):
                run.status = "running"
                db.commit()
                run = pipeline_service.run_pipeline(db, run)
                result = {"id": run.id, "status": run.status}
        except Exception as exc:
            run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
            if run:
                run.status = "failed"
                run.current_step = run.current_step or "rollback"
                prefix = run.logs or ""
                run.logs = f"{prefix}\nERROR: {exc}".strip()
                run.finished_at = datetime.now(timezone.utc)
                db.commit()
            result = {"id": run_id, "status": "failed", "error": str(exc)}

        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if run and run.status in _TERMINAL_STATUSES and prune_pipeline_runs(db, run.app_env_id):
            db.commit()

        # 创建通知
        if run and run.status in ("success", "failed"):
            ntype = NotificationType.PIPELINE_SUCCESS if run.status == "success" else NotificationType.PIPELINE_FAILED
            try:
                env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
                app_name = (db.query(App).filter(App.id == run.app_id).first().name) if run.app_id else ""
                env_name = env.env_name if env else ""
                create_notification(
                    db,
                    user_id=run.triggered_by,
                    type=ntype,
                    title=f"发布{'成功' if run.status == 'success' else '失败'}：{app_name}/{env_name}",
                    content=f"发布 #{run.build_number or run.id} — {run.image_tag}",
                    resource_type="pipeline_run",
                    resource_id=run.id,
                )
            except Exception:
                pass

        notify_pipeline_result(run_id)

        run = db.query(PipelineRun).filter(PipelineRun.id == run_id).first()
        if run and run.status in _TERMINAL_STATUSES:
            from app.services.pipeline_queue_service import dispatch_next_queued_run

            dispatch_next_queued_run(db, run.project_id, run.app_id)
        return result
    finally:
        db.close()
