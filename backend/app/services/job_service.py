from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import Host, JobHostResult, JobRun, User
from app.services.audit_service import record_audit
from app.services.auth_engine import auth_engine
from app.services.ssh_tunnel import run_remote_command
from app.services.terminal_guard import check_script_dangerous


def get_executable_hosts(db: Session, user, project_id: int | None = None) -> list[Host]:
    q = db.query(Host)
    if project_id is not None:
        q = q.filter(Host.project_id == project_id)
    if user.is_superuser:
        return q.order_by(Host.name).all()
    hosts = q.order_by(Host.name).all()
    return [h for h in hosts if auth_engine.can_access_host(db, user, h.id, "execute_script")]


class JobService:
    def run_job(self, db: Session, run_id: int) -> JobRun:
        run = db.query(JobRun).filter(JobRun.id == run_id).first()
        if not run:
            raise ValueError("作业不存在")

        results = db.query(JobHostResult).filter(JobHostResult.job_run_id == run_id).all()
        run.status = "running"
        db.commit()

        dangerous, rule, line_no = check_script_dangerous(run.script, scope="job")
        if dangerous:
            msg = f"脚本第 {line_no} 行命中危险命令规则: {rule}"
            for result in results:
                result.status = "blocked"
                result.output = msg
                result.finished_at = datetime.now(timezone.utc)
            run.status = "blocked"
            run.finished_at = datetime.now(timezone.utc)
            trigger = db.query(User).filter(User.id == run.triggered_by).first()
            record_audit(
                db,
                user_id=run.triggered_by,
                action="job:blocked",
                resource_type="job_run",
                resource_id=str(run.id),
                detail={"rule": rule, "line": line_no, "script_preview": run.script[:500]},
                actor_username=trigger.username if trigger else None,
                commit=False,
            )
            db.commit()
            db.refresh(run)
            return run

        def execute_one(result_id: int, host_id: int, script: str, timeout: int) -> bool:
            thread_db = SessionLocal()
            try:
                host = thread_db.query(Host).filter(Host.id == host_id).first()
                result = thread_db.query(JobHostResult).filter(JobHostResult.id == result_id).first()
                if not host or not result:
                    return False

                result.status = "running"
                result.started_at = datetime.now(timezone.utc)
                thread_db.commit()

                if not host.credential_id:
                    result.status = "failed"
                    result.output = "主机未绑定 SSH 凭证"
                    result.finished_at = datetime.now(timezone.utc)
                    thread_db.commit()
                    return False

                code, out, err = run_remote_command(thread_db, host, script, timeout=timeout)
                output = "".join(part for part in (out, err) if part)
                result.exit_code = code
                result.output = output
                result.status = "success" if code == 0 else "failed"
                result.finished_at = datetime.now(timezone.utc)
                thread_db.commit()
                return code == 0
            except Exception as exc:
                result = thread_db.query(JobHostResult).filter(JobHostResult.id == result_id).first()
                if result:
                    result.status = "failed"
                    result.output = str(exc)
                    result.finished_at = datetime.now(timezone.utc)
                    thread_db.commit()
                return False
            finally:
                thread_db.close()

        max_workers = min(10, max(len(results), 1))
        outcomes: list[bool] = []
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(execute_one, r.id, r.host_id, run.script, run.timeout_seconds) for r in results
            ]
            for future in as_completed(futures):
                outcomes.append(future.result())

        run = db.query(JobRun).filter(JobRun.id == run_id).first()
        successes = sum(1 for ok in outcomes if ok)
        if successes == len(outcomes):
            run.status = "success"
        elif successes == 0:
            run.status = "failed"
        else:
            run.status = "partial"
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(run)
        return run


job_service = JobService()
