from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import Host, JobHostResult, JobRun, JobSchedule, JobTemplate, User
from app.schemas import (
    JobHostOut,
    JobHostResultOut,
    JobMarketplaceCategoryAdminOut,
    JobMarketplaceCategoryCreate,
    JobMarketplaceCategoryOut,
    JobMarketplaceCategoryUpdate,
    JobMarketplaceTemplateAdminOut,
    JobMarketplaceTemplateCreate,
    JobMarketplaceTemplateOut,
    JobMarketplaceTemplateUpdate,
    JobRunDetailOut,
    JobRunOut,
    JobRunTrigger,
    JobScheduleCreate,
    JobScheduleOut,
    JobScheduleUpdate,
    JobTemplateCreate,
    JobTemplateOut,
    JobTemplateUpdate,
    MessageOut,
)
from app.services.job_template_marketplace import (
    create_category,
    create_marketplace_template,
    delete_category,
    delete_marketplace_template,
    get_marketplace_template,
    list_admin_categories,
    list_admin_templates,
    list_categories,
    list_marketplace_templates,
    update_category,
    update_marketplace_template,
)
from app.services.auth_engine import auth_engine
from app.services.job_dispatch_service import JobDispatchError, create_and_dispatch_job, resolve_job_payload
from app.services.audit_service import client_ip, record_audit
from app.services.job_schedule_service import (
    compute_next_run,
    refresh_schedule_next_run,
    trigger_schedule,
    validate_cron_expression,
    validate_timezone,
)
from app.services.job_service import get_executable_hosts, job_service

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


@router.get("/template-marketplace/categories", response_model=list[JobMarketplaceCategoryOut])
def marketplace_categories(db: Session = Depends(get_db), _: User = Depends(require_permission("job:view"))):
    return [JobMarketplaceCategoryOut(**item) for item in list_categories(db)]


@router.get("/template-marketplace", response_model=list[JobMarketplaceTemplateOut])
def marketplace_templates(
    category: str | None = Query(default=None),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:view")),
):
    items = list_marketplace_templates(db, category=category, keyword=q)
    return [
        JobMarketplaceTemplateOut(
            key=item.key,
            name=item.name,
            category=item.category,
            category_label=item.category_label,
            description=item.description,
            script=item.script,
            timeout_seconds=item.timeout_seconds,
            tags=list(item.tags),
        )
        for item in items
    ]


@router.get("/template-marketplace/admin/categories", response_model=list[JobMarketplaceCategoryAdminOut])
def admin_marketplace_categories(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    return list_admin_categories(db)


@router.post(
    "/template-marketplace/admin/categories",
    response_model=JobMarketplaceCategoryAdminOut,
    status_code=status.HTTP_201_CREATED,
)
def admin_create_marketplace_category(
    body: JobMarketplaceCategoryCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    try:
        row = create_category(
            db,
            key=body.key,
            label=body.label,
            sort_order=body.sort_order,
            is_active=body.is_active,
        )
        db.commit()
        db.refresh(row)
        return row
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/template-marketplace/admin/categories/{category_id}", response_model=JobMarketplaceCategoryAdminOut)
def admin_update_marketplace_category(
    category_id: int,
    body: JobMarketplaceCategoryUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    try:
        row = update_category(
            db,
            category_id,
            label=body.label,
            sort_order=body.sort_order,
            is_active=body.is_active,
        )
        db.commit()
        db.refresh(row)
        return row
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/template-marketplace/admin/categories/{category_id}", response_model=MessageOut)
def admin_delete_marketplace_category(
    category_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    try:
        delete_category(db, category_id)
        db.commit()
        return MessageOut(message="分类已删除")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/template-marketplace/admin/templates", response_model=list[JobMarketplaceTemplateAdminOut])
def admin_marketplace_templates(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    rows = list_admin_templates(db)
    return [
        JobMarketplaceTemplateAdminOut(
            id=row.id,
            key=row.key,
            name=row.name,
            category=row.category.key,
            category_label=row.category.label,
            description=row.description,
            script=row.script,
            timeout_seconds=row.timeout_seconds,
            tags=list(row.tags or []),
            sort_order=row.sort_order,
            is_active=row.is_active,
        )
        for row in rows
    ]


@router.post(
    "/template-marketplace/admin/templates",
    response_model=JobMarketplaceTemplateAdminOut,
    status_code=status.HTTP_201_CREATED,
)
def admin_create_marketplace_template(
    body: JobMarketplaceTemplateCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    try:
        row = create_marketplace_template(
            db,
            key=body.key,
            name=body.name,
            category_key=body.category_key,
            description=body.description,
            script=body.script,
            timeout_seconds=body.timeout_seconds,
            tags=body.tags,
            sort_order=body.sort_order,
            is_active=body.is_active,
        )
        db.commit()
        db.refresh(row, attribute_names=["category"])
        return JobMarketplaceTemplateAdminOut(
            id=row.id,
            key=row.key,
            name=row.name,
            category=row.category.key,
            category_label=row.category.label,
            description=row.description,
            script=row.script,
            timeout_seconds=row.timeout_seconds,
            tags=list(row.tags or []),
            sort_order=row.sort_order,
            is_active=row.is_active,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/template-marketplace/admin/templates/{template_id}", response_model=JobMarketplaceTemplateAdminOut)
def admin_update_marketplace_template(
    template_id: int,
    body: JobMarketplaceTemplateUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    try:
        row = update_marketplace_template(
            db,
            template_id,
            name=body.name,
            category_key=body.category_key,
            description=body.description,
            script=body.script,
            timeout_seconds=body.timeout_seconds,
            tags=body.tags,
            sort_order=body.sort_order,
            is_active=body.is_active,
        )
        db.commit()
        db.refresh(row, attribute_names=["category"])
        return JobMarketplaceTemplateAdminOut(
            id=row.id,
            key=row.key,
            name=row.name,
            category=row.category.key,
            category_label=row.category.label,
            description=row.description,
            script=row.script,
            timeout_seconds=row.timeout_seconds,
            tags=list(row.tags or []),
            sort_order=row.sort_order,
            is_active=row.is_active,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/template-marketplace/admin/templates/{template_id}", response_model=MessageOut)
def admin_delete_marketplace_template(
    template_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("job:manage")),
):
    try:
        delete_marketplace_template(db, template_id)
        db.commit()
        return MessageOut(message="模板已删除")
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/template-marketplace/{template_key}/import", response_model=JobTemplateOut)
def import_marketplace_template(
    template_key: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    item = get_marketplace_template(db, template_key)
    if not item:
        raise HTTPException(status_code=404, detail="市场模板不存在")
    base_name = item.name
    name = base_name
    suffix = 1
    while (
        db.query(JobTemplate)
        .filter(JobTemplate.project_id == project_id, JobTemplate.name == name)
        .first()
    ):
        suffix += 1
        name = f"{base_name} ({suffix})"
    tpl = JobTemplate(
        project_id=project_id,
        name=name,
        script=item.script,
        description=f"[模板市场] {item.description}",
        timeout_seconds=item.timeout_seconds,
        created_by=user.id,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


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
        .filter(JobRun.project_id == project_id, JobRun.schedule_id.is_(None))
        .order_by(JobRun.id.desc())
        .limit(50)
        .all()
    )
    return _filter_manual_runs(db, user, runs)


def _filter_manual_runs(db: Session, user: User, runs: list[JobRun]) -> list[JobRun]:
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


def _filter_schedule_runs(db: Session, user: User, runs: list[JobRun]) -> list[JobRun]:
    if user.is_superuser:
        return runs
    schedule_ids = {run.schedule_id for run in runs if run.schedule_id}
    schedules = {
        s.id: s
        for s in db.query(JobSchedule).filter(JobSchedule.id.in_(schedule_ids)).all()
    } if schedule_ids else {}
    visible: list[JobRun] = []
    for run in runs:
        schedule = schedules.get(run.schedule_id) if run.schedule_id else None
        if schedule and _schedule_visible(db, user, schedule):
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
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    try:
        run = create_and_dispatch_job(
            db,
            project_id=project_id,
            user=user,
            name=body.name,
            script=body.script,
            template_id=body.template_id,
            host_ids=body.host_ids,
            timeout_seconds=body.timeout_seconds,
        )
    except JobDispatchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        db,
        user_id=user.id,
        action="job:trigger",
        project_id=project_id,
        resource_type="job_run",
        resource_id=str(run.id),
        detail={
            "run_id": run.id,
            "name": run.name,
            "host_count": len(body.host_ids),
            "template_id": body.template_id,
        },
        ip_address=client_ip(request),
        actor_username=user.username,
    )
    return run


def _schedule_visible(db: Session, user: User, schedule: JobSchedule) -> bool:
    if user.is_superuser:
        return True
    if schedule.created_by == user.id:
        return True
    if schedule.template_id and auth_engine.has_job_scope(db, user, schedule.template_id):
        return True
    if not schedule.template_id:
        return auth_engine.has_func_permission(user, "job:view")
    return False


def _apply_schedule_payload(
    db: Session,
    schedule: JobSchedule,
    *,
    project_id: int,
    user: User,
    name: str | None = None,
    description: str | None = None,
    template_id: int | None = None,
    script: str | None = None,
    host_ids: list[int] | None = None,
    timeout_seconds: int | None = None,
    cron_expression: str | None = None,
    timezone: str | None = None,
    is_enabled: bool | None = None,
) -> None:
    if name is not None:
        schedule.name = name.strip()
    if description is not None:
        schedule.description = description.strip() or None
    if template_id is not None:
        schedule.template_id = template_id
    if script is not None:
        schedule.script = script
    if host_ids is not None:
        schedule.host_ids = list(dict.fromkeys(host_ids))
    if timeout_seconds is not None:
        schedule.timeout_seconds = timeout_seconds
    if cron_expression is not None:
        schedule.cron_expression = validate_cron_expression(cron_expression)
    if timezone is not None:
        schedule.timezone = validate_timezone(timezone)
    if is_enabled is not None:
        schedule.is_enabled = is_enabled

    _, resolved_script, resolved_template_id, resolved_timeout, resolved_host_ids = resolve_job_payload(
        db,
        project_id=project_id,
        user=user,
        name=schedule.name,
        script=schedule.script,
        template_id=schedule.template_id,
        host_ids=list(schedule.host_ids or []),
        timeout_seconds=schedule.timeout_seconds,
    )
    schedule.script = resolved_script
    schedule.template_id = resolved_template_id
    schedule.timeout_seconds = resolved_timeout
    schedule.host_ids = resolved_host_ids
    if schedule.is_enabled:
        refresh_schedule_next_run(schedule)
    else:
        schedule.next_run_at = None


@router.get("/schedules", response_model=list[JobScheduleOut])
def list_schedules(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:view")),
    project_id: int = Depends(get_current_project_id),
):
    rows = (
        db.query(JobSchedule)
        .filter(JobSchedule.project_id == project_id)
        .order_by(JobSchedule.id.desc())
        .all()
    )
    return [row for row in rows if _schedule_visible(db, user, row)]


@router.get("/schedules/runs", response_model=list[JobRunOut])
def list_schedule_runs(
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:view")),
    project_id: int = Depends(get_current_project_id),
):
    runs = (
        db.query(JobRun)
        .filter(JobRun.project_id == project_id, JobRun.schedule_id.isnot(None))
        .order_by(JobRun.id.desc())
        .limit(50)
        .all()
    )
    return _filter_schedule_runs(db, user, runs)


@router.post("/schedules", response_model=JobScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(
    body: JobScheduleCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    try:
        schedule = JobSchedule(
            project_id=project_id,
            name=body.name.strip(),
            description=(body.description or "").strip() or None,
            template_id=body.template_id,
            script=body.script or "",
            host_ids=list(dict.fromkeys(body.host_ids)),
            timeout_seconds=body.timeout_seconds or 120,
            cron_expression=validate_cron_expression(body.cron_expression),
            timezone=validate_timezone(body.timezone),
            is_enabled=body.is_enabled,
            created_by=user.id,
        )
        _apply_schedule_payload(
            db,
            schedule,
            project_id=project_id,
            user=user,
            script=schedule.script,
            template_id=schedule.template_id,
            host_ids=list(schedule.host_ids or []),
            timeout_seconds=schedule.timeout_seconds,
        )
        db.add(schedule)
        db.commit()
        db.refresh(schedule)
        return schedule
    except (JobDispatchError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/schedules/{schedule_id}", response_model=JobScheduleOut)
def update_schedule(
    schedule_id: int,
    body: JobScheduleUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    schedule = (
        db.query(JobSchedule)
        .filter(JobSchedule.id == schedule_id, JobSchedule.project_id == project_id)
        .first()
    )
    if not schedule:
        raise HTTPException(status_code=404, detail="定时作业不存在")
    if not user.is_superuser and schedule.created_by != user.id:
        raise HTTPException(status_code=403, detail="仅创建者可修改")
    try:
        _apply_schedule_payload(
            db,
            schedule,
            project_id=project_id,
            user=user,
            name=body.name,
            description=body.description,
            template_id=body.template_id,
            script=body.script,
            host_ids=body.host_ids,
            timeout_seconds=body.timeout_seconds,
            cron_expression=body.cron_expression,
            timezone=body.timezone,
            is_enabled=body.is_enabled,
        )
        db.commit()
        db.refresh(schedule)
        return schedule
    except (JobDispatchError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/schedules/{schedule_id}", response_model=MessageOut)
def delete_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    schedule = (
        db.query(JobSchedule)
        .filter(JobSchedule.id == schedule_id, JobSchedule.project_id == project_id)
        .first()
    )
    if not schedule:
        raise HTTPException(status_code=404, detail="定时作业不存在")
    if schedule.created_by != user.id and not user.is_superuser:
        raise HTTPException(status_code=403, detail="仅创建者或管理员可删除")
    db.delete(schedule)
    db.commit()
    return MessageOut(message="定时作业已删除")


@router.post("/schedules/{schedule_id}/run-now", response_model=JobRunOut)
def run_schedule_now(
    schedule_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("job:execute")),
    project_id: int = Depends(get_current_project_id),
):
    schedule = (
        db.query(JobSchedule)
        .filter(JobSchedule.id == schedule_id, JobSchedule.project_id == project_id)
        .first()
    )
    if not schedule:
        raise HTTPException(status_code=404, detail="定时作业不存在")
    if not _schedule_visible(db, user, schedule):
        raise HTTPException(status_code=403, detail="无权执行该定时作业")
    try:
        run_id = trigger_schedule(db, schedule)
        run = db.query(JobRun).filter(JobRun.id == run_id).first()
        if not run:
            raise HTTPException(status_code=500, detail="作业创建失败")
        return run
    except JobDispatchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
