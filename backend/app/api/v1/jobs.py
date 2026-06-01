import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.core.database import SessionLocal, get_db
from app.middleware.permissions import require_permission
from app.models import Host, JobHostResult, JobRun, JobTemplate, User
from app.schemas import (
    JobHostOut,
    JobHostResultOut,
    JobRunDetailOut,
    JobRunOut,
    JobRunTrigger,
    JobTemplateCreate,
    JobTemplateOut,
    JobTemplateUpdate,
    MessageOut,
)
from app.services.auth_engine import auth_engine
from app.services.job_service import get_executable_hosts, job_service
from app.services.commercial_facade import check_script_dangerous
from app.services.redis_lock import celery_available

router = APIRouter(prefix="/jobs", tags=["批量作业"])


def _run_detail(db: Session, run: JobRun) -> JobRunDetailOut:
    results = []
    for r in run.results:
        host = db.query(Host).filter(Host.id == r.host_id).first()
        results.append(
            JobHostResultOut(
                id=r.id,
                host_id=r.host_id,
                host_name=host.name if host else None,
                hostname=host.hostname if host else None,
                status=r.status,
                exit_code=r.exit_code,
                output=r.output,
                started_at=r.started_at,
                finished_at=r.finished_at,
            )
        )
    return JobRunDetailOut(
        id=run.id,
        name=run.name,
        script=run.script,
        template_id=run.template_id,
        host_ids=run.host_ids or [],
        timeout_seconds=run.timeout_seconds,
        status=run.status,
        triggered_by=run.triggered_by,
        created_at=run.created_at,
        finished_at=run.finished_at,
        results=results,
    )


def _dispatch_job(run_id: int) -> None:
    db = SessionLocal()
    try:
        job_service.run_job(db, run_id)
    finally:
        db.close()


@router.get("/hosts", response_model=list[JobHostOut])
def list_executable_hosts(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:view")),
    project_id: int = Depends(get_current_project_id),
):
    hosts = get_executable_hosts(db, user, project_id=project_id)
    return [
        JobHostOut(
            id=h.id,
            name=h.name,
            hostname=h.hostname,
            port=h.port,
            host_type=h.host_type.value,
            has_credential=bool(h.credential_id),
        )
        for h in hosts
    ]


@router.get("/templates", response_model=list[JobTemplateOut])
def list_templates(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user: User = Depends(require_permission("job:view")),
):
    templates = (
        db.query(JobTemplate)
        .filter(JobTemplate.project_id == project_id)
        .order_by(JobTemplate.id.desc())
        .all()
    )
    if user.is_superuser:
        return templates
    return [t for t in templates if auth_engine.has_job_scope(db, user, t.id)]


@router.post("/templates", response_model=JobTemplateOut, status_code=status.HTTP_201_CREATED)
def create_template(
    body: JobTemplateCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    if not body.script.strip():
        raise HTTPException(status_code=400, detail="脚本内容不能为空")
    tpl = JobTemplate(
        project_id=project_id,
        name=body.name,
        script=body.script,
        description=body.description,
        timeout_seconds=body.timeout_seconds,
        created_by=user.id,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


@router.put("/templates/{template_id}", response_model=JobTemplateOut)
def update_template(
    template_id: int,
    body: JobTemplateUpdate,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user: User = Depends(require_permission("job:execute")),
):
    tpl = db.query(JobTemplate).filter(JobTemplate.id == template_id, JobTemplate.project_id == project_id).first()
    if not tpl:
        raise HTTPException(status_code=404, detail="模板不存在")
    if not user.is_superuser and not auth_engine.has_job_scope(db, user, tpl.id):
        raise HTTPException(status_code=403, detail="无权修改该作业模板")
    if body.name is not None:
        tpl.name = body.name
    if body.script is not None:
        if not body.script.strip():
            raise HTTPException(status_code=400, detail="脚本内容不能为空")
        tpl.script = body.script
    if body.description is not None:
        tpl.description = body.description
    if body.timeout_seconds is not None:
        tpl.timeout_seconds = body.timeout_seconds
    db.commit()
    db.refresh(tpl)
    return tpl


@router.delete("/templates/{template_id}", response_model=MessageOut)
def delete_template(
    template_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user: User = Depends(require_permission("job:execute")),
):
    tpl = db.query(JobTemplate).filter(JobTemplate.id == template_id, JobTemplate.project_id == project_id).first()
    if not tpl:
        raise HTTPException(status_code=404, detail="模板不存在")
    if not user.is_superuser and not auth_engine.has_job_scope(db, user, tpl.id):
        raise HTTPException(status_code=403, detail="无权删除该作业模板")
    db.delete(tpl)
    db.commit()
    return MessageOut(message="已删除")


@router.get("/runs", response_model=list[JobRunOut])
def list_runs(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user: User = Depends(require_permission("job:view")),
):
    runs = (
        db.query(JobRun)
        .filter(JobRun.project_id == project_id)
        .order_by(JobRun.id.desc())
        .limit(50)
        .all()
    )
    if user.is_superuser:
        return runs
    visible: list[JobRun] = []
    for run in runs:
        if run.template_id:
            if auth_engine.has_job_scope(db, user, run.template_id):
                visible.append(run)
        else:
            visible.append(run)
    return visible


@router.get("/runs/{run_id}", response_model=JobRunDetailOut)
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: User = Depends(require_permission("job:view")),
):
    run = db.query(JobRun).filter(JobRun.id == run_id, JobRun.project_id == project_id).first()
    if not run:
        raise HTTPException(status_code=404, detail="作业记录不存在")
    return _run_detail(db, run)


@router.post("/runs", response_model=JobRunOut, status_code=status.HTTP_201_CREATED)
def trigger_job(
    body: JobRunTrigger,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    script = body.script
    timeout = body.timeout_seconds or 120
    name = body.name
    template_id = body.template_id

    if body.template_id:
        tpl = db.query(JobTemplate).filter(
            JobTemplate.id == body.template_id,
            JobTemplate.project_id == project_id,
        ).first()
        if not tpl:
            raise HTTPException(status_code=404, detail="模板不存在")
        if not auth_engine.has_job_scope(db, user, tpl.id):
            raise HTTPException(status_code=403, detail="无权访问该脚本")
        script = script or tpl.script
        timeout = body.timeout_seconds or tpl.timeout_seconds
        name = name or tpl.name

    if not script or not script.strip():
        raise HTTPException(status_code=400, detail="请提供脚本或选择模板")
    dangerous, rule, line_no = check_script_dangerous(script, scope="job")
    if dangerous:
        raise HTTPException(
            status_code=400,
            detail=f"脚本第 {line_no} 行命中危险命令规则「{rule}」，已拒绝执行",
        )
    if not name:
        name = f"作业-{datetime.now(timezone.utc).strftime('%m%d-%H%M')}"

    host_ids = list(dict.fromkeys(body.host_ids))
    for host_id in host_ids:
        ok, msg = auth_engine.triple_check(db, user, host_id=host_id, asset_action="execute_script")
        if not ok:
            raise HTTPException(status_code=403, detail=f"主机 {host_id}: {msg}")

    hosts = db.query(Host).filter(Host.project_id == project_id, Host.id.in_(host_ids)).all()
    if len(hosts) != len(host_ids):
        raise HTTPException(status_code=400, detail="部分主机不存在或不属于当前项目")
    for host in hosts:
        if not host.credential_id:
            raise HTTPException(status_code=400, detail=f"主机 {host.name} 未绑定 SSH 凭证")

    run = JobRun(
        project_id=project_id,
        name=name,
        script=script,
        template_id=template_id,
        host_ids=host_ids,
        timeout_seconds=timeout,
        status="pending",
        triggered_by=user.id,
    )
    db.add(run)
    db.flush()

    for host_id in host_ids:
        db.add(JobHostResult(job_run_id=run.id, host_id=host_id, status="pending"))
    db.commit()
    db.refresh(run)

    if celery_available():
        from app.tasks.job_tasks import run_job_task

        run.status = "queued"
        db.commit()
        run_job_task.delay(run.id)
        return run

    threading.Thread(target=_dispatch_job, args=(run.id,), daemon=True).start()
    return run
