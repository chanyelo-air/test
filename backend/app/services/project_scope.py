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


def get_node_or_404(db: Session, node_id: int) -> CmdbNode:
    node = db.query(CmdbNode).filter(CmdbNode.id == node_id).first()
    if not node:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="节点不存在")
    return node


def build_cmdb_node_label(db: Session, node_id: int) -> str:
    node = db.query(CmdbNode).filter(CmdbNode.id == node_id).first()
    if not node:
        return f"节点 #{node_id}"
    project = db.query(Project).filter(Project.id == node.project_id).first()
    project_name = project.name if project else f"项目#{node.project_id}"
    nodes = db.query(CmdbNode).filter(CmdbNode.project_id == node.project_id).all()
    by_id = {n.id: n for n in nodes}
    parts: list[str] = []
    current = node
    while current:
        parts.append(current.name)
        current = by_id.get(current.parent_id) if current.parent_id else None
    parts.reverse()
    return f"{project_name} / {' / '.join(parts)}"


def get_project_host(db: Session, project_id: int, host_id: int) -> Host:
    host = db.query(Host).filter(Host.id == host_id, Host.project_id == project_id).first()
    if not host:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="主机不存在或不属于当前项目")
    return host


def list_cmdb_node_options(db: Session, user) -> list[dict]:
    """跨项目 CMDB 分组选项（全局配置等场景）。"""
    query = db.query(Project).filter(Project.is_active.is_(True))
    accessible = auth_engine.accessible_project_ids(db, user)
    if accessible is not None:
        if not accessible:
            return []
        query = query.filter(Project.id.in_(accessible))
    projects = query.order_by(Project.name.asc()).all()

    options: list[dict] = []
    for project in projects:
        nodes = (
            db.query(CmdbNode)
            .filter(CmdbNode.project_id == project.id)
            .order_by(CmdbNode.sort_order.asc(), CmdbNode.id.asc())
            .all()
        )
        if not nodes:
            continue
        by_parent: dict[int | None, list[CmdbNode]] = {}
        for node in nodes:
            by_parent.setdefault(node.parent_id, []).append(node)

        def walk(parent_id: int | None, prefix: str) -> None:
            for node in by_parent.get(parent_id, []):
                segment = f"{prefix} / {node.name}" if prefix else node.name
                options.append(
                    {
                        "id": node.id,
                        "project_id": project.id,
                        "project_name": project.name,
                        "label": f"{project.name} / {segment}",
                    }
                )
                walk(node.id, segment)

        walk(None, "")
    return options
