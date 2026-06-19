"""资产授权 API。"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import AssetGrant, GranteeType, GrantTargetType, Project, User
from app.schemas import (
    AssetGrantBatchCreate,
    AssetGrantCreate,
    AssetGrantOut,
    AssetGrantResourcesOut,
    MessageOut,
    ProjectOut,
)
from app.services.asset_grants import (
    ACTIONS_BY_TARGET,
    create_grants_multi,
    enrich_grant,
    list_grant_resources,
    normalize_allow_actions,
    resolve_grant_project_id,
    validate_grant_payload,
)
from app.services.auth_engine import auth_engine
from app.services.audit_service import client_ip, record_audit

router = APIRouter(prefix="/cmdb", tags=["CMDB"])


def _audit_grant(
    db: Session,
    actor: User,
    request: Request | None,
    action: str,
    *,
    grant_id: int | None = None,
    detail: dict | None = None,
    project_id: int | None = None,
) -> None:
    record_audit(
        db,
        user_id=actor.id,
        action=action,
        resource_type="asset_grant",
        resource_id=str(grant_id) if grant_id is not None else None,
        project_id=project_id,
        detail=detail,
        ip_address=client_ip(request),
        actor_username=actor.username,
        commit=False,
    )


@router.get("/asset-grants/projects", response_model=list[ProjectOut])
def list_asset_grant_projects(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("asset_grant:view")),
):
    return db.query(Project).order_by(Project.name).all()


@router.get("/asset-grants/actions")
def list_asset_grant_actions(_: object = Depends(require_permission("asset_grant:view"))):
    return ACTIONS_BY_TARGET


@router.get("/asset-grants/resources", response_model=AssetGrantResourcesOut)
def get_asset_grant_resources(
    project_id: int = Query(..., ge=1),
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("asset_grant:view")),
):
    try:
        return list_grant_resources(db, project_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/asset-grants", response_model=list[AssetGrantOut])
def list_asset_grants(
    db: Session = Depends(get_db),
    _: object = Depends(require_permission("asset_grant:view")),
):
    grants = db.query(AssetGrant).order_by(AssetGrant.id.desc()).all()
    return [AssetGrantOut(**enrich_grant(db, g)) for g in grants]


@router.post("/asset-grants/batch", response_model=list[AssetGrantOut], status_code=status.HTTP_201_CREATED)
def create_asset_grants_batch(
    body: AssetGrantBatchCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("asset_grant:manage")),
):
    try:
        grants = create_grants_multi(
            db,
            grantee_type=body.grantee_type,
            grantee_id=body.grantee_id,
            target_host_ids=body.target_host_ids,
            target_app_ids=body.target_app_ids,
            target_job_ids=body.target_job_ids,
            target_database_ids=body.target_database_ids,
            allow_actions=body.allow_actions,
            database_allow_actions=body.database_allow_actions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    project_id = resolve_grant_project_id(db, grants[0]) if grants else None
    _audit_grant(
        db,
        actor,
        request,
        "asset_grant:create_batch",
        detail={
            "grantee_type": body.grantee_type,
            "grantee_id": body.grantee_id,
            "grant_count": len(grants),
            "target_host_ids": body.target_host_ids,
            "target_app_ids": body.target_app_ids,
            "target_job_ids": body.target_job_ids,
            "target_database_ids": body.target_database_ids,
            "allow_actions": body.allow_actions,
            "database_allow_actions": body.database_allow_actions,
        },
        project_id=project_id,
    )
    db.commit()
    return [AssetGrantOut(**enrich_grant(db, g)) for g in grants]


@router.post("/asset-grants", response_model=AssetGrantOut, status_code=status.HTTP_201_CREATED)
def create_asset_grant(
    body: AssetGrantCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("asset_grant:manage")),
):
    try:
        validate_grant_payload(
            body.target_type,
            target_project_id=body.target_project_id,
            target_node_id=body.target_node_id,
            target_host_id=body.target_host_id,
            target_app_id=body.target_app_id,
            target_job_id=body.target_job_id,
            target_database_id=body.target_database_id,
            allow_actions=body.allow_actions,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    actions = normalize_allow_actions(body.target_type, body.allow_actions)
    grant = AssetGrant(
        grantee_type=GranteeType(body.grantee_type),
        grantee_id=body.grantee_id,
        target_type=GrantTargetType(body.target_type),
        target_project_id=body.target_project_id,
        target_node_id=body.target_node_id,
        target_host_id=body.target_host_id,
        target_app_id=body.target_app_id,
        target_job_id=body.target_job_id,
        target_database_id=body.target_database_id,
        allow_actions=actions,
    )
    db.add(grant)
    db.flush()
    enriched = enrich_grant(db, grant)
    _audit_grant(
        db,
        actor,
        request,
        "asset_grant:create",
        grant_id=grant.id,
        project_id=enriched.get("project_id"),
        detail={
            "grantee_type": body.grantee_type,
            "grantee_id": body.grantee_id,
            "target_type": body.target_type,
            "target_label": enriched.get("target_label"),
            "allow_actions": actions,
        },
    )
    db.commit()
    db.refresh(grant)
    return AssetGrantOut(**enrich_grant(db, grant))


@router.delete("/asset-grants/{grant_id}", response_model=MessageOut)
def delete_asset_grant(
    grant_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    _: object = Depends(require_permission("asset_grant:manage")),
):
    grant = db.query(AssetGrant).filter(AssetGrant.id == grant_id).first()
    if not grant:
        raise HTTPException(status_code=404, detail="授权记录不存在")
    if not user.is_superuser:
        project_id = resolve_grant_project_id(db, grant)
        accessible = auth_engine.accessible_project_ids(db, user)
        if accessible is not None and (project_id is None or project_id not in accessible):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权删除该项目的授权")
    enriched = enrich_grant(db, grant)
    _audit_grant(
        db,
        user,
        request,
        "asset_grant:delete",
        grant_id=grant_id,
        project_id=enriched.get("project_id"),
        detail={
            "grantee_type": grant.grantee_type.value,
            "grantee_id": grant.grantee_id,
            "target_type": grant.target_type.value,
            "target_label": enriched.get("target_label"),
            "allow_actions": grant.allow_actions,
        },
    )
    db.delete(grant)
    db.commit()
    return MessageOut(message="已删除")
