"""安全审计 API（商业版：会话录像、危险命令）。"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import Host, User
from app.schemas import (
    DangerousRuleCreate,
    DangerousRuleOut,
    DangerousRuleUpdate,
    TerminalSessionListOut,
    TerminalSessionOut,
)
from opsplatform_commercial.deps import require_commercial_active, require_commercial_feature
from opsplatform_commercial.services.security import security_service
from opsplatform_commercial.services.session_cast_recorder import detect_recording_format, normalize_asciicast

router = APIRouter(prefix="/security", tags=["安全-商业"])


def _session_out(db: Session, record) -> TerminalSessionOut:
    user = db.query(User).filter(User.id == record.user_id).first()
    host = db.query(Host).filter(Host.id == record.host_id).first()
    fmt = getattr(record, "recording_format", None) or detect_recording_format(record.transcript)
    return TerminalSessionOut(
        id=record.id,
        user_id=record.user_id,
        username=user.username if user else None,
        host_id=record.host_id,
        host_name=host.name if host else None,
        ip_address=record.ip_address,
        status=record.status,
        started_at=record.started_at,
        ended_at=record.ended_at,
        recording_format=fmt,
        transcript_size=len(record.transcript or ""),
    )


@router.get(
    "/sessions",
    response_model=TerminalSessionListOut,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("session_recordings"))],
)
def list_session_records(
    user_id: int | None = None,
    host_id: int | None = None,
    status: str | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("security:view")),
):
    items, total = security_service.list_sessions(
        db, user_id=user_id, host_id=host_id, status=status, page=page, page_size=page_size
    )
    return TerminalSessionListOut(items=[_session_out(db, r) for r in items], total=total)


@router.get(
    "/sessions/{record_id}",
    response_model=TerminalSessionOut,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("session_recordings"))],
)
def get_session_record(
    record_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("security:view")),
):
    record = security_service.get_session(db, record_id)
    if not record:
        raise HTTPException(status_code=404, detail="会话录像不存在")
    out = _session_out(db, record)
    transcript = record.transcript or ""
    if out.recording_format == "asciicast":
        transcript = normalize_asciicast(transcript)
    return out.model_copy(update={"transcript": transcript})


@router.get(
    "/dangerous-rules",
    response_model=list[DangerousRuleOut],
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("dangerous_rules"))],
)
def list_dangerous_rules(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("security:view")),
):
    return security_service.list_rules(db)


@router.post(
    "/dangerous-rules",
    response_model=DangerousRuleOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("dangerous_rules"))],
)
def create_dangerous_rule(
    body: DangerousRuleCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("security:manage")),
):
    try:
        return security_service.create_rule(db, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put(
    "/dangerous-rules/{rule_id}",
    response_model=DangerousRuleOut,
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("dangerous_rules"))],
)
def update_dangerous_rule(
    rule_id: int,
    body: DangerousRuleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("security:manage")),
):
    try:
        return security_service.update_rule(db, rule_id, **body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete(
    "/dangerous-rules/{rule_id}",
    dependencies=[Depends(require_commercial_active), Depends(require_commercial_feature("dangerous_rules"))],
)
def delete_dangerous_rule(
    rule_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("security:manage")),
):
    try:
        security_service.delete_rule(db, rule_id)
        return {"message": "已删除"}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
