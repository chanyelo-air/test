"""通知中心 API — 列表 / 未读数 / 标为已读。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, field_serializer
from sqlalchemy.orm import Session

from app.api.deps import get_db, get_current_user
from app.models import User
from app.services.notification_service import (
    get_unread_count,
    get_user_notifications,
    mark_all_as_read,
    mark_as_read,
    count_user_notifications,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


class NotificationOut(BaseModel):
    id: int
    user_id: int
    type: str
    title: str
    content: str | None
    resource_type: str
    resource_id: int
    is_read: bool
    created_at: datetime

    model_config = {"from_attributes": True}

    @field_serializer("created_at")
    def serialize_created_at(self, dt: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()


class NotificationListOut(BaseModel):
    items: list[NotificationOut]
    total: int


class UnreadCountOut(BaseModel):
    count: int


class MessageOut(BaseModel):
    message: str


@router.get("", response_model=NotificationListOut)
def list_notifications(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    unread_only: bool = Query(False),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """获取当前用户的通知列表。"""
    offset = (page - 1) * page_size
    items = get_user_notifications(
        db, user.id, limit=page_size, offset=offset, unread_only=unread_only,
    )
    return NotificationListOut(
        items=[NotificationOut.model_validate(n) for n in items],
        total=count_user_notifications(db, user.id, unread_only=unread_only),
    )


@router.get("/unread-count", response_model=UnreadCountOut)
def unread_count(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """获取当前用户的未读通知数。"""
    return UnreadCountOut(count=get_unread_count(db, user.id))


@router.put("/{notification_id}/read", response_model=MessageOut)
def read_notification(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """将一条通知标为已读。"""
    n = mark_as_read(db, notification_id, user.id)
    if not n:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="通知不存在")
    return MessageOut(message="ok")


@router.put("/read-all", response_model=MessageOut)
def read_all_notifications(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """将所有未读通知标为已读。"""
    mark_all_as_read(db, user.id)
    return MessageOut(message="ok")
