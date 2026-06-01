"""云主机同步 API（商业版）。"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import Credential
from app.schemas import CloudRegionsOut, CloudSyncRequest, CmdbSyncResult
from app.services.cmdb_service import ALIYUN_REGIONS, TENCENT_REGIONS, CmdbServiceError, sync_cloud_hosts
from app.services.project_scope import get_project_node
from opsplatform_commercial.deps import require_commercial_active, require_commercial_feature

router = APIRouter(prefix="/cmdb", tags=["CMDB-商业"])


@router.get(
    "/cloud/regions",
    response_model=CloudRegionsOut,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("cloud_sync"))],
)
def get_cloud_regions(_: object = Depends(require_permission("cmdb:view"))):
    return CloudRegionsOut(aliyun=ALIYUN_REGIONS, tencent=TENCENT_REGIONS)


@router.post(
    "/sync/aliyun",
    response_model=CmdbSyncResult,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("cloud_sync"))],
)
def sync_aliyun_hosts(
    body: CloudSyncRequest,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
):
    get_project_node(db, project_id, body.node_id)
    cred = db.query(Credential).filter(
        Credential.id == body.credential_id,
        Credential.project_id == project_id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="凭证不存在或不属于当前项目")
    try:
        return sync_cloud_hosts(db, "aliyun", body.credential_id, body.region, body.node_id)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post(
    "/sync/tencent",
    response_model=CmdbSyncResult,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("cloud_sync"))],
)
def sync_tencent_hosts(
    body: CloudSyncRequest,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("cmdb:manage")),
):
    get_project_node(db, project_id, body.node_id)
    cred = db.query(Credential).filter(
        Credential.id == body.credential_id,
        Credential.project_id == project_id,
    ).first()
    if not cred:
        raise HTTPException(status_code=404, detail="凭证不存在或不属于当前项目")
    try:
        return sync_cloud_hosts(db, "tencent", body.credential_id, body.region, body.node_id)
    except CmdbServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
