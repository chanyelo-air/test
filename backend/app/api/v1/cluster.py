from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.security import get_password_hash, verify_password
from app.middleware.permissions import require_permission
from app.models import User
from app.models.cluster_node import ClusterNode, ClusterNodeEvent
from app.schemas.cluster import (
    ClusterNodeEventOut,
    ClusterNodeHeartbeat,
    ClusterNodeOut,
    ClusterNodeUpdate,
    NodeRegisterRequest,
    NodeRegisterResponse,
)
from app.core.config import settings

router = APIRouter(prefix="/cluster", tags=["集群管理"])

REGISTER_KEY_HEADER = "X-Register-Key"
HEARTBEAT_TIMEOUT_SECONDS = 90


def _get_node_or_404(db: Session, node_id: str) -> ClusterNode:
    node = db.query(ClusterNode).filter(ClusterNode.node_id == node_id).first()
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="节点不存在")
    return node


def _record_event(
    db: Session,
    node_id: str,
    event_type: str,
    message: str | None = None,
    metadata_: dict | None = None,
) -> None:
    event = ClusterNodeEvent(
        node_id=node_id,
        event_type=event_type,
        message=message,
        event_metadata=metadata_ or {},
    )
    db.add(event)


@router.post("/nodes/register", response_model=NodeRegisterResponse)
def register_node(
    body: NodeRegisterRequest,
    register_key: str = Header(..., alias=REGISTER_KEY_HEADER),
    db: Session = Depends(get_db),
):
    expected_key = settings.secret_key
    if register_key != expected_key:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无效的注册密钥")

    existing = db.query(ClusterNode).filter(ClusterNode.node_id == body.node_id).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="节点 ID 已存在")

    raw_token = f"{body.node_id}:{body.role}:{datetime.now(timezone.utc).isoformat()}"
    token_hash = get_password_hash(raw_token)

    node = ClusterNode(
        node_id=body.node_id,
        role=body.role,
        labels=body.labels,
        ip_address=body.ip_address,
        docker_version=body.docker_version,
        total_cpus=body.total_cpus,
        total_memory_bytes=body.total_memory_bytes,
        token_hash=token_hash,
    )
    db.add(node)
    _record_event(db, body.node_id, "registered", "节点注册成功")
    db.commit()
    db.refresh(node)

    return NodeRegisterResponse(node=node, token=raw_token)


@router.post("/nodes/heartbeat", response_model=ClusterNodeOut)
def node_heartbeat(
    body: ClusterNodeHeartbeat,
    authorization: str = Header(..., alias="Authorization"),
    db: Session = Depends(get_db),
):
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的令牌格式")
    raw_token = authorization.removeprefix("Bearer ")

    node_id = raw_token.split(":")[0] if ":" in raw_token else None
    if not node_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效的节点令牌")

    node = _get_node_or_404(db, node_id)
    if not verify_password(raw_token, node.token_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="节点令牌校验失败")

    node.used_cpus = body.used_cpus
    node.used_memory_bytes = body.used_memory_bytes
    node.running_containers = body.running_containers
    node.last_seen_at = datetime.now(timezone.utc)
    node.status = "active"

    db.commit()
    db.refresh(node)
    return node


@router.get("/nodes", response_model=list[ClusterNodeOut])
def list_nodes(
    status: str | None = Query(None),
    role: str | None = Query(None),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cluster:view")),
):
    query = db.query(ClusterNode)
    if status:
        query = query.filter(ClusterNode.status == status)
    if role:
        query = query.filter(ClusterNode.role == role)
    return query.order_by(ClusterNode.registered_at.desc()).all()


@router.get("/nodes/{node_id}", response_model=ClusterNodeOut)
def get_node(
    node_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cluster:view")),
):
    return _get_node_or_404(db, node_id)


@router.patch("/nodes/{node_id}", response_model=ClusterNodeOut)
def update_node(
    node_id: str,
    body: ClusterNodeUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cluster:manage")),
):
    node = _get_node_or_404(db, node_id)
    if body.labels is not None:
        node.labels = body.labels
    if body.role is not None:
        node.role = body.role
    _record_event(db, node_id, "updated", "节点标签/角色已更新")
    db.commit()
    db.refresh(node)
    return node


@router.delete("/nodes/{node_id}")
def remove_node(
    node_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cluster:manage")),
):
    node = _get_node_or_404(db, node_id)
    db.delete(node)
    _record_event(db, node_id, "removed", "节点已移除")
    db.commit()
    return {"detail": "节点已移除"}


@router.post("/nodes/{node_id}/drain", response_model=ClusterNodeOut)
def drain_node(
    node_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cluster:manage")),
):
    node = _get_node_or_404(db, node_id)
    node.status = "drained"
    _record_event(db, node_id, "drained", "节点已排空")
    db.commit()
    db.refresh(node)
    return node


@router.get("/nodes/{node_id}/history", response_model=list[ClusterNodeEventOut])
def node_history(
    node_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("cluster:view")),
):
    _get_node_or_404(db, node_id)
    return (
        db.query(ClusterNodeEvent)
        .filter(ClusterNodeEvent.node_id == node_id)
        .order_by(ClusterNodeEvent.created_at.desc())
        .all()
    )
