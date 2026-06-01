from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.models import CmdbNode, Host, Project
from app.services.auth_engine import auth_engine


def ensure_project_root_node(db: Session, project: Project) -> CmdbNode:
    root = (
        db.query(CmdbNode)
        .filter(CmdbNode.project_id == project.id, CmdbNode.parent_id.is_(None))
        .order_by(CmdbNode.id.asc())
        .first()
    )
    if root:
        return root
    node = CmdbNode(
        parent_id=None,
        project_id=project.id,
        name=project.name,
        path="/",
        description=f"项目 {project.name} 根目录",
    )
    db.add(node)
    db.flush()
    node.path = f"/{node.id}/"
    return node


def resolve_project_id(db: Session, user, project_id: int) -> int:
    project = db.query(Project).filter(Project.id == project_id, Project.is_active.is_(True)).first()
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="项目不存在或已停用")
    if not auth_engine.is_project_member(db, user, project_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="非项目成员")
    return project_id


def get_project_node(db: Session, project_id: int, node_id: int) -> CmdbNode:
    node = db.query(CmdbNode).filter(CmdbNode.id == node_id, CmdbNode.project_id == project_id).first()
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="节点不存在或不属于当前项目")
    return node


def get_project_host(db: Session, project_id: int, host_id: int) -> Host:
    host = db.query(Host).filter(Host.id == host_id, Host.project_id == project_id).first()
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="主机不存在或不属于当前项目")
    return host
