"""文件大小限制（读取全局配置）。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.services.system_settings_service import get_cached


def sftp_max_upload_mb(db: Session | None = None) -> int:
    return int(get_cached("sftp_max_upload_mb", db) or 8192)


def sftp_max_upload_bytes(db: Session | None = None) -> int:
    return sftp_max_upload_mb(db) * 1024 * 1024


def sftp_max_read_kb(db: Session | None = None) -> int:
    return int(get_cached("sftp_max_read_kb", db) or 512)


def sftp_max_read_bytes(db: Session | None = None) -> int:
    return sftp_max_read_kb(db) * 1024


def platform_logo_max_mb(db: Session | None = None) -> int:
    return int(get_cached("platform_logo_max_mb", db) or 2)


def platform_logo_max_bytes(db: Session | None = None) -> int:
    return platform_logo_max_mb(db) * 1024 * 1024


def http_max_body_mb(db: Session | None = None) -> int:
    return int(get_cached("http_max_body_mb", db) or 64)


def http_max_body_bytes(db: Session | None = None) -> int:
    return http_max_body_mb(db) * 1024 * 1024


def file_limits_payload(db: Session | None = None) -> dict[str, int]:
    return {
        "sftp_max_upload_mb": sftp_max_upload_mb(db),
        "sftp_max_read_kb": sftp_max_read_kb(db),
        "platform_logo_max_mb": platform_logo_max_mb(db),
        "http_max_body_mb": http_max_body_mb(db),
    }
