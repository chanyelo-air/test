"""权限工单 API。"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import AccessRequest, AccessRequestStatus, User
from app.schemas import (
    AccessRequestCreate,
    AccessRequestDecision,
    AccessRequestDurationOption,
    AccessRequestOut,
    AssetGrantResourcesOut,
    ProjectOut,
)
from app.services.access_request_service import (
    approve_access_request,
    cancel_access_request,
    create_access_request,
    enrich_access_request,
    get_request_resources,
    list_grant_duration_options,
    list_request_projects,
    reject_access_request,
)
from app.services.asset_grants import ACTIONS_BY_TARGET
from app.services.auth_service import get_user_permissions

router = APIRouter(prefix="/access-requests", tags=["权限工单"])


def _can_approve(user: User) -> bool:
    perms = get_user_permissions(user)
    return "*" in perms or "ticket:approve" in perms


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    perms = get_user_permissions(user)
    if "*" not in perms and "ticket:submit" not in perms and "ticket:approve" not in perms:
        raise HTTPException(status_code=403, detail="无权限")
    return list_request_projects(db, user)


@router.get("/resources", response_model=AssetGrantResourcesOut)
def get_resources(
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    perms = get_user_permissions(user)
    if "*" not in perms and "ticket:submit" not in perms and "ticket:approve" not in perms:
        raise HTTPException(status_code=403, detail="无权限")
    try:
        return get_request_resources(db, project_id, user)
    except ValueError as exc:
        msg = str(exc)
        if "无权" in msg:
            raise HTTPException(status_code=403, detail=msg) from exc
        raise HTTPException(status_code=404, detail=msg) from exc


@router.get("/actions")
def list_host_actions(user: User = Depends(get_current_user)):
    perms = get_user_permissions(user)
    if "*" not in perms and "ticket:submit" not in perms:
        raise HTTPException(status_code=403, detail="无权限")
    return {"host": ACTIONS_BY_TARGET["host"], "database": ACTIONS_BY_TARGET["database"]}


@router.get("/durations", response_model=list[AccessRequestDurationOption])
def list_durations(user: User = Depends(get_current_user)):
    perms = get_user_permissions(user)
    if "*" not in perms and "ticket:approve" not in perms:
        raise HTTPException(status_code=403, detail="无权限")
    return list_grant_duration_options()


@router.get("", response_model=list[AccessRequestOut])
def list_access_requests(
    scope: str = Query("mine", pattern="^(mine|pending|all)$"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("ticket:view")),
):
    q = db.query(AccessRequest).order_by(AccessRequest.id.desc())
    if scope == "mine":
        q = q.filter(AccessRequest.applicant_id == user.id)
    elif scope == "pending":
        if not _can_approve(user):
            raise HTTPException(status_code=403, detail="无审批权限")
        q = q.filter(AccessRequest.status == AccessRequestStatus.PENDING)
    elif scope == "all":
        if not _can_approve(user):
            raise HTTPException(status_code=403, detail="无审批权限")
    rows = q.all()
    return [AccessRequestOut(**enrich_access_request(db, r)) for r in rows]


@router.post("", response_model=AccessRequestOut, status_code=status.HTTP_201_CREATED)
def submit_access_request(
    body: AccessRequestCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("ticket:submit")),
):
    try:
        req = create_access_request(
            db,
            applicant=user,
            project_id=body.project_id,
            target_host_ids=body.target_host_ids,
            target_app_ids=body.target_app_ids,
            target_database_ids=body.target_database_ids,
            allow_actions=body.allow_actions,
            database_allow_actions=body.database_allow_actions,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AccessRequestOut(**enrich_access_request(db, req))


@router.post("/{request_id}/approve", response_model=AccessRequestOut)
def approve_request(
    request_id: int,
    body: AccessRequestDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("ticket:approve")),
):
    req = db.query(AccessRequest).filter(AccessRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="工单不存在")
    try:
        req = approve_access_request(
            db,
            req=req,
            approver=user,
            comment=body.comment,
            duration=body.duration,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AccessRequestOut(**enrich_access_request(db, req))


@router.post("/{request_id}/reject", response_model=AccessRequestOut)
def reject_request(
    request_id: int,
    body: AccessRequestDecision,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("ticket:approve")),
):
    req = db.query(AccessRequest).filter(AccessRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="工单不存在")
    try:
        req = reject_access_request(db, req=req, approver=user, comment=body.comment)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AccessRequestOut(**enrich_access_request(db, req))


@router.post("/{request_id}/cancel", response_model=AccessRequestOut)
def cancel_request(
    request_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("ticket:submit")),
):
    req = db.query(AccessRequest).filter(AccessRequest.id == request_id).first()
    if not req:
        raise HTTPException(status_code=404, detail="工单不存在")
    try:
        req = cancel_access_request(db, req=req, user=user)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return AccessRequestOut(**enrich_access_request(db, req))
