"""云主机同步 API。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import CloudSyncMode, CloudSyncRule, Credential, CmdbNode
from app.schemas import (
    CloudRegionsOut,
    CloudSyncRequest,
    CloudSyncRuleCreate,
    CloudSyncRuleOut,
    CloudSyncRuleUpdate,
    CmdbSyncResult,
    MessageOut,
)
from app.services.cmdb_service import ALIYUN_REGIONS, TENCENT_REGIONS, CmdbServiceError, execute_cloud_sync_rule, sync_cloud_hosts
from app.services.project_scope import get_project_node

router = APIRouter(prefix="/cmdb", tags=["CMDB"])


def _rule_out(db: Session, rule: CloudSyncRule) -> CloudSyncRuleOut:
    cred = db.query(Credential).filter(Credential.id == rule.credential_id).first()
    node = db.query(CmdbNode).filter(CmdbNode.id == rule.node_id).first()
    return CloudSyncRuleOut(
        id=rule.id,
        project_id=rule.project_id,
        name=rule.name,
        provider=rule.provider,
        credential_id=rule.credential_id,
        credential_name=cred.name if cred else None,
        region=rule.region,
        node_id=rule.node_id,
        node_name=node.name if node else None,
        sync_mode=rule.sync_mode.value if hasattr(rule.sync_mode, "value") else str(rule.sync_mode),
        is_enabled=rule.is_enabled,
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
    get_project_node(db, project_id, node_id)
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
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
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
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return _rule_out(db, rule)


@router.put("/cloud-sync-rules/{rule_id}", response_model=CloudSyncRuleOut)
def update_cloud_sync_rule(
    rule_id: int,
    body: CloudSyncRuleUpdate,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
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

    if body.name is not None:
        rule.name = body.name.strip()
    if body.provider is not None:
        rule.provider = body.provider
    if body.credential_id is not None:
        rule.credential_id = body.credential_id
    if body.region is not None:
        rule.region = body.region.strip()
    if body.node_id is not None:
        rule.node_id = body.node_id
    if body.sync_mode is not None:
        rule.sync_mode = CloudSyncMode.AUTO if body.sync_mode == "auto" else CloudSyncMode.MANUAL
    if body.is_enabled is not None:
        rule.is_enabled = body.is_enabled

    db.commit()
    db.refresh(rule)
    return _rule_out(db, rule)


@router.delete("/cloud-sync-rules/{rule_id}", response_model=MessageOut)
def delete_cloud_sync_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
):
    rule = db.query(CloudSyncRule).filter(
        CloudSyncRule.id == rule_id,
        CloudSyncRule.project_id == project_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="同步规则不存在")
    db.delete(rule)
    db.commit()
    return MessageOut(message="已删除")


@router.post("/cloud-sync-rules/{rule_id}/run", response_model=CmdbSyncResult)
def run_cloud_sync_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
):
    rule = db.query(CloudSyncRule).filter(
        CloudSyncRule.id == rule_id,
        CloudSyncRule.project_id == project_id,
    ).first()
    if not rule:
        raise HTTPException(status_code=404, detail="同步规则不存在")
    try:
        return execute_cloud_sync_rule(db, rule)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sync/aliyun", response_model=CmdbSyncResult)
def sync_aliyun_hosts(
    body: CloudSyncRequest,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
):
    _validate_rule_refs(
        db,
        project_id,
        credential_id=body.credential_id,
        node_id=body.node_id,
        provider="aliyun",
    )
    try:
        return sync_cloud_hosts(db, "aliyun", body.credential_id, body.region, body.node_id)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sync/tencent", response_model=CmdbSyncResult)
def sync_tencent_hosts(
    body: CloudSyncRequest,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
):
    _validate_rule_refs(
        db,
        project_id,
        credential_id=body.credential_id,
        node_id=body.node_id,
        provider="tencent",
    )
    try:
        return sync_cloud_hosts(db, "tencent", body.credential_id, body.region, body.node_id)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
