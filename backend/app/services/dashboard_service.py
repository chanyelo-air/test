from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import App, Credential, Host, JobRun, PipelineRun, Project, ProjectMember, User
from app.services.auth_engine import auth_engine
from app.services.auth_service import get_user_permissions
from app.services.job_service import get_executable_hosts
from app.services.terminal_session import get_connectable_hosts


def _user_project_ids(db: Session, user: User) -> list[int] | None:
    if user.is_superuser:
        return None
    return [m.project_id for m in db.query(ProjectMember).filter_by(user_id=user.id).all()]


def _accessible_hosts(db: Session, user: User, current_project_id: int | None = None) -> list[Host]:
    if current_project_id is not None:
        hosts = db.query(Host).filter(Host.project_id == current_project_id).all()
        return auth_engine.filter_hosts_for_user(db, user, hosts, current_project_id)
    if user.is_superuser:
        return db.query(Host).all()
    host_ids: set[int] = set()
    for host in get_connectable_hosts(db, user):
        host_ids.add(host.id)
    for host in get_executable_hosts(db, user):
        host_ids.add(host.id)
    if not host_ids:
        return []
    return db.query(Host).filter(Host.id.in_(host_ids)).all()


def _host_health_stats(hosts: list[Host]) -> dict:
    online = sum(1 for h in hosts if h.is_alive and h.last_probed_at is not None)
    offline = sum(1 for h in hosts if not h.is_alive and h.last_probed_at is not None)
    unknown = sum(1 for h in hosts if h.last_probed_at is None)
    probed = online + offline
    rate = round(online / probed, 4) if probed else None
    return {
        "host_online_count": online,
        "host_offline_count": offline,
        "host_unknown_count": unknown,
        "host_online_rate": rate,
    }


def _accessible_host_count(db: Session, user: User, current_project_id: int | None = None) -> int:
    return len(_accessible_hosts(db, user, current_project_id))


def get_dashboard_stats(db: Session, user: User, current_project_id: int | None = None) -> dict:
    perms = get_user_permissions(user)
    if current_project_id is not None:
        project_ids = [current_project_id]
    else:
        project_ids = _user_project_ids(db, user)

    if project_ids is None:
        project_count = db.query(Project).filter(Project.is_active.is_(True)).count()
    else:
        project_count = (
            db.query(Project).filter(Project.id.in_(project_ids), Project.is_active.is_(True)).count()
            if project_ids
            else 0
        )

    if current_project_id is not None:
        accessible_hosts = _accessible_hosts(db, user, current_project_id)
        host_count = len(accessible_hosts)
    else:
        accessible_hosts = _accessible_hosts(db, user, None) if user.is_superuser or "cmdb:view" in perms or "*" in perms else []
        host_count = len(accessible_hosts)

    health_stats = _host_health_stats(accessible_hosts) if accessible_hosts else {
        "host_online_count": 0,
        "host_offline_count": 0,
        "host_unknown_count": 0,
        "host_online_rate": None,
    }

    if project_ids is None:
        app_count = db.query(App).count()
    elif project_ids:
        app_count = db.query(App).filter(App.project_id.in_(project_ids)).count()
    else:
        app_count = 0

    credential_count = 0
    if user.is_superuser or "credential:view" in perms or "*" in perms:
        if current_project_id is not None:
            credential_count = db.query(Credential).filter(Credential.project_id == current_project_id).count()
        else:
            credential_count = db.query(Credential).count()

    since_7d = datetime.now(timezone.utc) - timedelta(days=7)

    pipeline_q = db.query(PipelineRun)
    if project_ids is not None:
        pipeline_q = pipeline_q.filter(PipelineRun.project_id.in_(project_ids)) if project_ids else pipeline_q.filter(False)

    pipeline_running = pipeline_q.filter(PipelineRun.status.in_(("pending", "queued", "running"))).count()
    pipeline_failed_7d = pipeline_q.filter(
        PipelineRun.status == "failed", PipelineRun.created_at >= since_7d
    ).count()
    pipeline_success_7d = pipeline_q.filter(
        PipelineRun.status == "success", PipelineRun.created_at >= since_7d
    ).count()

    recent_pipeline = []
    if user.is_superuser or "pipeline:view" in perms or "*" in perms:
        runs = pipeline_q.order_by(PipelineRun.id.desc()).limit(8).all()
        from app.models import AppEnv

        for run in runs:
            app = db.query(App).filter(App.id == run.app_id).first()
            env = db.query(AppEnv).filter(AppEnv.id == run.app_env_id).first()
            recent_pipeline.append(
                {
                    "id": run.id,
                    "project_id": run.project_id,
                    "app_name": app.name if app else None,
                    "env_name": env.env_name if env else None,
                    "image_tag": run.image_tag,
                    "status": run.status,
                    "created_at": run.created_at,
                }
            )

    job_failed_7d = 0
    job_success_7d = 0
    recent_jobs = []
    if user.is_superuser or "job:view" in perms or "*" in perms:
        job_q = db.query(JobRun)
        if current_project_id is not None:
            job_q = job_q.filter(JobRun.project_id == current_project_id)
        job_failed_7d = job_q.filter(JobRun.status == "failed", JobRun.created_at >= since_7d).count()
        job_success_7d = job_q.filter(
            JobRun.status.in_(("success", "partial")), JobRun.created_at >= since_7d
        ).count()
        for run in job_q.order_by(JobRun.id.desc()).limit(8).all():
            recent_jobs.append(
                {
                    "id": run.id,
                    "name": run.name,
                    "status": run.status,
                    "host_count": len(run.host_ids or []),
                    "created_at": run.created_at,
                }
            )

    return {
        "project_count": project_count,
        "host_count": host_count,
        **health_stats,
        "app_count": app_count,
        "credential_count": credential_count,
        "pipeline_running": pipeline_running,
        "pipeline_failed_7d": pipeline_failed_7d,
        "pipeline_success_7d": pipeline_success_7d,
        "job_failed_7d": job_failed_7d,
        "job_success_7d": job_success_7d,
        "recent_pipeline_runs": recent_pipeline,
        "recent_job_runs": recent_jobs,
    }
