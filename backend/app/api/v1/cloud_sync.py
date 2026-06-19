"""云主机同步 API。"""

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import CloudSyncMode, CloudSyncRule, Credential, User
from app.schemas import (
    CloudRegionsOut,
    CloudSyncRequest,
    CloudSyncRuleCreate,
    CloudSyncRuleOut,
    CloudSyncRuleUpdate,
    CmdbSyncResult,
    MessageOut,
)
from app.services.cmdb_service import (
    ALIYUN_REGIONS,
    TENCENT_REGIONS,
    CmdbServiceError,
    execute_cloud_sync_rule,
    normalize_exclude_patterns,
    sync_cloud_hosts,
)
from app.services.project_scope import build_cmdb_node_label, get_node_or_404, get_project_node
from app.services.audit_service import client_ip, record_audit

router = APIRouter(prefix="/cmdb", tags=["CMDB"])


def _audit_cloud(
    db: Session,
    actor: User,
    request: Request | None,
    project_id: int,
    action: str,
    *,
    resource_id: str | int | None = None,
    detail: dict | None = None,
) -> None:
    record_audit(
        db,
        user_id=actor.id,
        action=action,
        resource_type="cloud_sync",
        resource_id=str(resource_id) if resource_id is not None else None,
        project_id=project_id,
        detail=detail,
        ip_address=client_ip(request),
        actor_username=actor.username,
        commit=False,
    )


def _rule_out(db: Session, rule: CloudSyncRule) -> CloudSyncRuleOut:
    cred = db.query(Credential).filter(Credential.id == rule.credential_id).first()
    return CloudSyncRuleOut(
        id=rule.id,
        project_id=rule.project_id,
        name=rule.name,
        provider=rule.provider,
        credential_id=rule.credential_id,
        credential_name=cred.name if cred else None,
        region=rule.region,
        node_id=rule.node_id,
        node_name=build_cmdb_node_label(db, rule.node_id),
        sync_mode=rule.sync_mode.value if hasattr(rule.sync_mode, "value") else str(rule.sync_mode),
        is_enabled=rule.is_enabled,
        exclude_name_patterns=normalize_exclude_patterns(rule.exclude_name_patterns),
        exclude_ip_patterns=normalize_exclude_patterns(rule.exclude_ip_patterns),
        last_sync_at=rule.last_sync_at,
        last_sync_status=rule.last_sync_status,
        last_sync_message=rule.last_sync_message,
        created_at=rule.created_at,
        updated_at=rule.updated_at,
    )


def _validate_rule_refs(
    db: Session,
    project_id: int,
    *,
    credential_id: int,
    node_id: int,
    provider: str,
) -> None:
    get_node_or_404(db, node_id)
    cred = db.query(Credential).filter(
        Credential.id == credential_id,
        Credential.project_id == project_id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="凭证不存在或不属于当前项目")
    if provider not in ("aliyun", "tencent"):
        raise HTTPException(status_code=400, detail="不支持的云厂商")


@router.get("/cloud/regions", response_model=CloudRegionsOut)
def get_cloud_regions(_: object = Depends(require_permission("cmdb:view"))):
    return CloudRegionsOut(aliyun=ALIYUN_REGIONS, tencent=TENCENT_REGIONS)


@router.get("/cloud-sync-rules", response_model=list[CloudSyncRuleOut])
def list_cloud_sync_rules(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:view")),
):
    rules = (
        db.query(CloudSyncRule)
        .filter(CloudSyncRule.project_id == project_id)
        .order_by(CloudSyncRule.id.desc())
        .all()
    )
    return [_rule_out(db, r) for r in rules]


@router.post("/cloud-sync-rules", response_model=CloudSyncRuleOut, status_code=201)
def create_cloud_sync_rule(
    body: CloudSyncRuleCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    _validate_rule_refs(
        db,
        project_id,
        credential_id=body.credential_id,
        node_id=body.node_id,
        provider=body.provider,
    )
    mode = CloudSyncMode.AUTO if body.sync_mode == "auto" else CloudSyncMode.MANUAL
    rule = CloudSyncRule(
        project_id=project_id,
        name=body.name.strip(),
        provider=body.provider,
        credential_id=body.credential_id,
        region=body.region.strip(),
        node_id=body.node_id,
        sync_mode=mode,
        is_enabled=body.is_enabled,
        exclude_name_patterns=normalize_exclude_patterns(body.exclude_name_patterns),
        exclude_ip_patterns=normalize_exclude_patterns(body.exclude_ip_patterns),
    )
    db.add(rule)
    db.flush()
    _audit_cloud(
        db,
        actor,
        request,
        project_id,
        "cloud_sync:rule_create",
        resource_id=rule.id,
        detail={
            "name": rule.name,
            "provider": rule.provider,
            "region": rule.region,
            "node_id": rule.node_id,
            "sync_mode": body.sync_mode,
            "is_enabled": rule.is_enabled,
        },
    )
    db.commit()
    db.refresh(rule)
    return _rule_out(db, rule)


@router.put("/cloud-sync-rules/{rule_id}", response_model=CloudSyncRuleOut)
def update_cloud_sync_rule(
    rule_id: int,
    body: CloudSyncRuleUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    rule = db.query(CloudSyncRule).filter(
        CloudSyncRule.id == rule_id,
        CloudSyncRule.project_id == project_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="同步规则不存在")

    provider = body.provider or rule.provider
    credential_id = body.credential_id if body.credential_id is not None else rule.credential_id
    node_id = body.node_id if body.node_id is not None else rule.node_id
    if any(v is not None for v in (body.provider, body.credential_id, body.node_id)):
        _validate_rule_refs(
            db,
            project_id,
            credential_id=credential_id,
            node_id=node_id,
            provider=provider,
        )

    changes: list[str] = []
    if body.name is not None:
        rule.name = body.name.strip()
        changes.append("name")
    if body.provider is not None:
        rule.provider = body.provider
        changes.append("provider")
    if body.credential_id is not None:
        rule.credential_id = body.credential_id
        changes.append("credential_id")
    if body.region is not None:
        rule.region = body.region.strip()
        changes.append("region")
    if body.node_id is not None:
        rule.node_id = body.node_id
        changes.append("node_id")
    if body.sync_mode is not None:
        rule.sync_mode = CloudSyncMode.AUTO if body.sync_mode == "auto" else CloudSyncMode.MANUAL
        changes.append("sync_mode")
    if body.is_enabled is not None:
        rule.is_enabled = body.is_enabled
        changes.append("is_enabled")
    if body.exclude_name_patterns is not None:
        rule.exclude_name_patterns = normalize_exclude_patterns(body.exclude_name_patterns)
        changes.append("exclude_name_patterns")
    if body.exclude_ip_patterns is not None:
        rule.exclude_ip_patterns = normalize_exclude_patterns(body.exclude_ip_patterns)
        changes.append("exclude_ip_patterns")

    if changes:
        _audit_cloud(
            db,
            actor,
            request,
            project_id,
            "cloud_sync:rule_update",
            resource_id=rule.id,
            detail={"name": rule.name, "provider": rule.provider, "changes": changes},
        )
    db.commit()
    db.refresh(rule)
    return _rule_out(db, rule)


@router.delete("/cloud-sync-rules/{rule_id}", response_model=MessageOut)
def delete_cloud_sync_rule(
    rule_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    rule = db.query(CloudSyncRule).filter(
        CloudSyncRule.id == rule_id,
        CloudSyncRule.project_id == project_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="同步规则不存在")
    _audit_cloud(
        db,
        actor,
        request,
        project_id,
        "cloud_sync:rule_delete",
        resource_id=rule.id,
        detail={"name": rule.name, "provider": rule.provider, "region": rule.region},
    )
    db.delete(rule)
    db.commit()
    return MessageOut(message="已删除")


@router.post("/cloud-sync-rules/{rule_id}/run", response_model=CmdbSyncResult)
def run_cloud_sync_rule(
    rule_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    rule = db.query(CloudSyncRule).filter(
        CloudSyncRule.id == rule_id,
        CloudSyncRule.project_id == project_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="同步规则不存在")
    try:
        result = execute_cloud_sync_rule(db, rule)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_cloud(
        db,
        actor,
        request,
        project_id,
        "cloud_sync:run",
        resource_id=rule.id,
        detail={
            "name": rule.name,
            "provider": rule.provider,
            "region": rule.region,
            "created": result.get("created", 0),
            "updated": result.get("updated", 0),
            "total_fetched": result.get("total_fetched", 0),
        },
    )
    db.commit()
    return result


@router.post("/sync/aliyun", response_model=CmdbSyncResult)
def sync_aliyun_hosts(
    body: CloudSyncRequest,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    _validate_rule_refs(
        db,
        project_id,
        credential_id=body.credential_id,
        node_id=body.node_id,
        provider="aliyun",
    )
    try:
        result = sync_cloud_hosts(
            db,
            "aliyun",
            body.credential_id,
            body.region,
            body.node_id,
            exclude_name_patterns=body.exclude_name_patterns,
            exclude_ip_patterns=body.exclude_ip_patterns,
        )
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_cloud(
        db,
        actor,
        request,
        project_id,
        "cloud_sync:sync",
        detail={
            "provider": "aliyun",
            "region": body.region,
            "node_id": body.node_id,
            "credential_id": body.credential_id,
            "created": result.get("created", 0),
            "updated": result.get("updated", 0),
            "skipped": result.get("skipped", 0),
            "total_fetched": result.get("total_fetched", 0),
        },
    )
    db.commit()
    return result


@router.post("/sync/tencent", response_model=CmdbSyncResult)
def sync_tencent_hosts(
    body: CloudSyncRequest,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("cmdb:manage")),
):
    _validate_rule_refs(
        db,
        project_id,
        credential_id=body.credential_id,
        node_id=body.node_id,
        provider="tencent",
    )
    try:
        result = sync_cloud_hosts(
            db,
            "tencent",
            body.credential_id,
            body.region,
            body.node_id,
            exclude_name_patterns=body.exclude_name_patterns,
            exclude_ip_patterns=body.exclude_ip_patterns,
        )
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _audit_cloud(
        db,
        actor,
        request,
        project_id,
        "cloud_sync:sync",
        detail={
            "provider": "tencent",
            "region": body.region,
            "node_id": body.node_id,
            "credential_id": body.credential_id,
            "created": result.get("created", 0),
            "updated": result.get("updated", 0),
            "skipped": result.get("skipped", 0),
            "total_fetched": result.get("total_fetched", 0),
        },
    )
    db.commit()
    return result
