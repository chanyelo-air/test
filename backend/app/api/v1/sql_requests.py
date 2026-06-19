"""SQL 变更工单 API。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import SqlChangeRequest, SqlChangeRequestStatus, User
from app.schemas import ProjectOut, SqlChangeRequestCreate, SqlChangeRequestDecision, SqlChangeRequestOut, SqlUploadOut
from app.services.audit_service import client_ip, record_audit
from app.services.auth_service import get_user_permissions
from app.services.sql_request_service import (
    MAX_SQL_TEXT_BYTES,
    approve_sql_request,
    build_sql_preview,
    cancel_sql_request,
    create_sql_request,
    enrich_sql_request,
    list_request_instances,
    list_request_projects,
    reject_sql_request,
)

router = APIRouter(prefix="/sql-requests", tags=["SQL 工单"])


def _can_approve(user: User) -> bool:
    perms = get_user_permissions(user)
    return "*" in perms or "sql_ticket:approve" in perms


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    perms = get_user_permissions(user)
    if "*" not in perms and "sql_ticket:submit" not in perms and "sql_ticket:approve" not in perms:
        raise HTTPException(status_code=403, detail="无权限")
    return list_request_projects(db, user)


@router.get("/instances")
def list_instances(
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    perms = get_user_permissions(user)
    if "*" not in perms and "sql_ticket:submit" not in perms and "sql_ticket:approve" not in perms:
        raise HTTPException(status_code=403, detail="无权限")
    try:
        return list_request_instances(db, project_id, user)
    except ValueError as exc:
        msg = str(exc)
        if "无权" in msg:
            raise HTTPException(status_code=403, detail=msg) from exc
        raise HTTPException(status_code=404, detail=msg) from exc


@router.post("/upload-sql", response_model=SqlUploadOut)
async def upload_sql_file(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:submit")),
):
    raw = await file.read()
    if len(raw) > MAX_SQL_TEXT_BYTES:
        raise HTTPException(status_code=413, detail=f"文件过大（上限 {MAX_SQL_TEXT_BYTES // 1024} KB）")
    for encoding in ("utf-8-sig", "utf-8", "gbk"):
        try:
            sql_text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            sql_text = ""
    else:
        sql_text = raw.decode("utf-8", errors="replace")
    if not sql_text.strip():
        raise HTTPException(status_code=400, detail="文件内容为空")
    return SqlUploadOut(sql_text=sql_text, filename=file.filename, size_bytes=len(raw))


@router.get("", response_model=list[SqlChangeRequestOut])
def list_sql_requests(
    scope: str = Query("mine", pattern="^(mine|pending|all)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:view")),
):
    q = db.query(SqlChangeRequest).order_by(SqlChangeRequest.id.desc())
    if scope == "mine":
        q = q.filter(SqlChangeRequest.applicant_id == user.id)
    elif scope == "pending":
        if not _can_approve(user):
            raise HTTPException(status_code=403, detail="无审批权限")
        q = q.filter(SqlChangeRequest.status == SqlChangeRequestStatus.PENDING)
    elif scope == "all":
        if not _can_approve(user):
            raise HTTPException(status_code=403, detail="无审批权限")
    rows = q.all()
    return [SqlChangeRequestOut(**enrich_sql_request(db, r)) for r in rows]


@router.get("/{request_id}", response_model=SqlChangeRequestOut)
def get_sql_request(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:view")),
):
    ticket = db.query(SqlChangeRequest).filter(SqlChangeRequest.id == request_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    if ticket.applicant_id != user.id and not _can_approve(user) and not user.is_superuser:
        raise HTTPException(status_code=403, detail="无权查看该工单")
    return SqlChangeRequestOut(**enrich_sql_request(db, ticket))


@router.get("/{request_id}/preview")
def preview_sql_request(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:view")),
):
    ticket = db.query(SqlChangeRequest).filter(SqlChangeRequest.id == request_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    if ticket.applicant_id != user.id and not _can_approve(user) and not user.is_superuser:
        raise HTTPException(status_code=403, detail="无权查看该工单")
    try:
        return build_sql_preview(db, ticket)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("", response_model=SqlChangeRequestOut, status_code=status.HTTP_201_CREATED)
def submit_sql_request(
    body: SqlChangeRequestCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:submit")),
):
    try:
        ticket = create_sql_request(
            db,
            applicant=user,
            project_id=body.project_id,
            instance_id=body.instance_id,
            db_name=body.db_name,
            sql_text=body.sql_text,
            reason=body.reason,
            rollback_sql=body.rollback_sql,
            batch_instance_ids=body.batch_instance_ids,
            execute_at=body.execute_at,
            source=body.source,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        db,
        user_id=user.id,
        action="sql_ticket:submit",
        project_id=body.project_id,
        resource_type="sql_change_request",
        resource_id=str(ticket.id),
        detail={
            "instance_id": body.instance_id,
            "risk_level": ticket.risk_level.value,
            "sql_preview": body.sql_text[:2000],
        },
        ip_address=client_ip(request),
        actor_username=user.username,
    )
    db.commit()
    return SqlChangeRequestOut(**enrich_sql_request(db, ticket))


@router.post("/{request_id}/approve", response_model=SqlChangeRequestOut)
def approve_sql_request_api(
    request_id: int,
    body: SqlChangeRequestDecision,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:approve")),
):
    ticket = db.query(SqlChangeRequest).filter(SqlChangeRequest.id == request_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    try:
        ticket = approve_sql_request(
            db,
            ticket=ticket,
            approver=user,
            comment=body.comment,
            delete_confirmed=body.delete_confirmed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        db,
        user_id=user.id,
        action="sql_ticket:approve",
        project_id=ticket.project_id,
        resource_type="sql_change_request",
        resource_id=str(ticket.id),
        detail={
            "status": ticket.status.value,
            "sql_ticket_id": ticket.id,
            "execution_result": ticket.execution_result,
        },
        ip_address=client_ip(request),
        actor_username=user.username,
        commit=False,
    )
    if ticket.status == SqlChangeRequestStatus.EXECUTED:
        record_audit(
            db,
            user_id=user.id,
            action="sql_ticket:execute",
            project_id=ticket.project_id,
            resource_type="sql_change_request",
            resource_id=str(ticket.id),
            detail={
                "sql_ticket_id": ticket.id,
                "sql_preview": ticket.sql_text[:2000],
                "execution_result": ticket.execution_result,
            },
            ip_address=client_ip(request),
            actor_username=user.username,
            commit=False,
        )
    db.commit()
    db.refresh(ticket)
    return SqlChangeRequestOut(**enrich_sql_request(db, ticket))


@router.post("/{request_id}/reject", response_model=SqlChangeRequestOut)
def reject_sql_request_api(
    request_id: int,
    body: SqlChangeRequestDecision,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:approve")),
):
    ticket = db.query(SqlChangeRequest).filter(SqlChangeRequest.id == request_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    try:
        ticket = reject_sql_request(db, ticket=ticket, approver=user, comment=body.comment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit(
        db,
        user_id=user.id,
        action="sql_ticket:reject",
        project_id=ticket.project_id,
        resource_type="sql_change_request",
        resource_id=str(ticket.id),
        detail={"sql_ticket_id": ticket.id, "comment": body.comment},
        ip_address=client_ip(request),
        actor_username=user.username,
    )
    return SqlChangeRequestOut(**enrich_sql_request(db, ticket))


@router.post("/{request_id}/cancel", response_model=SqlChangeRequestOut)
def cancel_sql_request_api(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("sql_ticket:submit")),
):
    ticket = db.query(SqlChangeRequest).filter(SqlChangeRequest.id == request_id).first()
    if not ticket:
        raise HTTPException(status_code=404, detail="工单不存在")
    try:
        ticket = cancel_sql_request(db, ticket=ticket, user=user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SqlChangeRequestOut(**enrich_sql_request(db, ticket))
