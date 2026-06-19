"""审计日志与会话录像保留清理。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models import AuditLog, TerminalSessionRecord
from app.services.system_settings_service import get_cached

SQL_AUDIT_ACTION_PREFIX = "database:"


def _retention_days(db: Session, key: str) -> int:
    try:
        return max(0, int(get_cached(key, db) or 0))
    except (TypeError, ValueError):
        return 0


def prune_audit_logs(db: Session) -> int:
    """清理平台操作审计（不含 database:* SQL 审计）。"""
    days = _retention_days(db, "audit_log_retention_days")
    if days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(AuditLog)
        .filter(AuditLog.created_at < cutoff)
        .filter(~AuditLog.action.like(f"{SQL_AUDIT_ACTION_PREFIX}%"))
        .delete(synchronize_session=False)
    )
    return deleted


def prune_sql_audit_logs(db: Session) -> int:
    """清理数据库 SQL / 实例操作审计（database:*）。"""
    days = _retention_days(db, "sql_audit_retention_days")
    if days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(AuditLog)
        .filter(AuditLog.created_at < cutoff)
        .filter(AuditLog.action.like(f"{SQL_AUDIT_ACTION_PREFIX}%"))
        .delete(synchronize_session=False)
    )
    return deleted


def prune_session_recordings(db: Session) -> int:
    days = _retention_days(db, "session_recording_retention_days")
    if days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    deleted = (
        db.query(TerminalSessionRecord)
        .filter(TerminalSessionRecord.started_at < cutoff)
        .delete(synchronize_session=False)
    )
    return deleted


def prune_all_retention(db: Session) -> dict[str, int]:
    audit_deleted = prune_audit_logs(db)
    sql_audit_deleted = prune_sql_audit_logs(db)
    session_deleted = prune_session_recordings(db)
    return {
        "audit_logs": audit_deleted,
        "sql_audit_logs": sql_audit_deleted,
        "session_recordings": session_deleted,
    }
