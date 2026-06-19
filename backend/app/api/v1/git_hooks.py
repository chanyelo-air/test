"""Git Push Webhook 接收端（无需登录，URL Token 鉴权）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.git_webhook_service import handle_git_webhook

router = APIRouter(prefix="/hooks", tags=["Webhooks"])


class GitWebhookOut(BaseModel):
    status: str
    message: str
    run_id: int | None = None


@router.post("/git/{token}", response_model=GitWebhookOut)
async def git_push_webhook(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
) -> GitWebhookOut:
    body = await request.body()
    result = handle_git_webhook(
        db,
        token=token,
        body=body,
        headers=dict(request.headers),
    )
    return GitWebhookOut(status=result.status, message=result.message, run_id=result.run_id)
