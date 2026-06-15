from sqlalchemy.orm import Session

from app.models import AppEnv, AppEnvHost, AppEnvNode, CmdbNode, Host


def hosts_under_node(db: Session, node_id: int) -> list[Host]:
    node = db.query(CmdbNode).filter(CmdbNode.id == node_id).first()
    if not node:
        return []
    prefix = node.path
    node_ids = [n.id for n in db.query(CmdbNode).filter(CmdbNode.path.like(f"{prefix}%")).all()]
    if not node_ids:
        return []
    return db.query(Host).filter(Host.node_id.in_(node_ids)).all()


def resolve_env_hosts(db: Session, env: AppEnv) -> list[tuple[Host, dict | None]]:
    result: list[tuple[Host, dict | None]] = []
    seen: set[int] = set()

    for binding in db.query(AppEnvHost).filter_by(app_env_id=env.id).all():
        host = db.query(Host).filter(Host.id == binding.host_id).first()
        if host and host.id not in seen:
            result.append((host, binding.config))
            seen.add(host.id)

    for binding in db.query(AppEnvNode).filter_by(app_env_id=env.id).all():
        for host in hosts_under_node(db, binding.node_id):
            if host.id not in seen:
                result.append((host, binding.config))
                seen.add(host.id)

    return result


def count_env_hosts(db: Session, env: AppEnv) -> int:
    return len(resolve_env_hosts(db, env))
