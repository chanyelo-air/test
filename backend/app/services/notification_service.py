"""通知服务 — 创建/查询/标为已读。"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.models import Notification, NotificationType


def create_notification(
    db: Session,
    *,
    user_id: int,
    type: NotificationType,
    title: str,
    content: str | None = None,
    resource_type: str | None = None,
    resource_id: int | None = None,
) -> Notification:
    """创建通知并清理旧数据，每个用户最多保留 5 条。"""
    n = Notification(
        user_id=user_id,
        type=type,
        title=title,
        content=content,
        resource_type=resource_type or "",
        resource_id=resource_id or 0,
        created_at=datetime.now(timezone.utc),
    )
    db.add(n)
    db.commit()
    # 只保留最近 5 条
    stale = (
        db.query(Notification.id)
        .filter(Notification.user_id == user_id)
        .order_by(desc(Notification.created_at))
        .offset(5)
        .all()
    )
    if stale:
        ids = [r[0] for r in stale]
        db.query(Notification).filter(Notification.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
    db.refresh(n)
    return n


def get_user_notifications(
    db: Session,
    user_id: int,
    *,
    limit: int = 20,
    offset: int = 0,
    unread_only: bool = False,
) -> list[Notification]:
    """获取用户的通知列表，按时间倒序。"""
    q = db.query(Notification).filter(Notification.user_id == user_id)
    if unread_only:
        q = q.filter(Notification.is_read.is_(False))
    return q.order_by(desc(Notification.created_at)).offset(offset).limit(limit).all()


def get_unread_count(db: Session, user_id: int) -> int:
    """获取用户未读通知数。"""
    return (
        db.query(Notification)
        .filter(Notification.user_id == user_id, Notification.is_read.is_(False))
        .count()
    )


def count_user_notifications(db: Session, user_id: int, unread_only: bool = False) -> int:
    """获取用户通知总数。"""
    q = db.query(Notification).filter(Notification.user_id == user_id)
    if unread_only:
        q = q.filter(Notification.is_read.is_(False))
    return q.count()


def mark_as_read(db: Session, notification_id: int, user_id: int) -> Notification | None:
    """将单条通知标为已读。"""
    n = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user_id,
    ).first()
    if n:
        n.is_read = True
        db.commit()
        db.refresh(n)
    return n


def mark_all_as_read(db: Session, user_id: int) -> int:
    """将用户所有未读通知标为已读，返回更新的条数。"""
    count = (
        db.query(Notification)
        .filter(Notification.user_id == user_id, Notification.is_read.is_(False))
        .update({"is_read": True})
    )
    db.commit()
    return count
