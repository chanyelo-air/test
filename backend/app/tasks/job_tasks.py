from app.core.database import SessionLocal
from app.services.job_service import job_service
from app.tasks.celery_app import celery_app


@celery_app.task(name="opsplatform.run_job", bind=True, max_retries=0)
def run_job_task(self, run_id: int) -> dict:
    db = SessionLocal()
    try:
        run = job_service.run_job(db, run_id)
        return {"id": run.id, "status": run.status}
    finally:
        db.close()
