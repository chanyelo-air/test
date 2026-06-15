from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.cluster_node import ClusterNode


def select_build_node(db: Session) -> ClusterNode | None:
    """Select the least-loaded active builder node."""
    nodes = (
        db.query(ClusterNode)
        .filter(
            ClusterNode.role == "builder",
            ClusterNode.status == "active",
            ClusterNode.last_seen_at >= datetime.now(timezone.utc) - timedelta(seconds=90),
        )
        .all()
    )
    if not nodes:
        return None
    nodes.sort(key=lambda n: n.used_cpus / n.total_cpus if n.total_cpus > 0 else 1.0)
    return nodes[0]


def dispatch_to_node(task_name: str, task_args: tuple = (), node_id: str | None = None) -> str:
    """Route a Celery task to a specific node queue.

    Falls back to the global 'celery' queue if no node is specified or no
    suitable node is found.
    """
    if node_id:
        queue = f"celery.{node_id}"
    else:
        node = select_build_node.__wrapped__(...) if hasattr(select_build_node, "__wrapped__") else None
        queue = f"celery.{node.node_id}" if node else "celery"

    try:
        from celery import current_app as celery_app
        task = celery_app.signature(task_name, args=task_args, queue=queue)
        return task.delay().id
    except ImportError:
        raise RuntimeError("Celery is not available")
