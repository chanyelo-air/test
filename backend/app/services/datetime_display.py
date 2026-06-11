"""面向通知/展示的本地时间格式化（存储仍为 UTC）。"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

DEFAULT_DISPLAY_TZ = "Asia/Shanghai"
_DISPLAY_FORMAT_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_api_datetime(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return ensure_utc(value)
    text = str(value).strip()
    if not text:
        return None
    if _DISPLAY_FORMAT_RE.match(text):
        return None
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    elif "T" in text and "+" not in text[10:] and not text.endswith("Z"):
        text = f"{text}+00:00"
    elif " " in text and "T" not in text and "+" not in text:
        text = f"{text.replace(' ', 'T')}+00:00"
    try:
        return ensure_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def get_display_timezone(db: Session | None = None) -> str:
    if db is not None:
        from app.services.job_schedule_service import validate_timezone
        from app.services.system_settings_service import get_cached

        raw = str(get_cached("platform_timezone", db) or "").strip()
        if raw:
            try:
                return validate_timezone(raw)
            except ValueError:
                pass
    return DEFAULT_DISPLAY_TZ


def format_display_datetime(
    value: datetime | str | None,
    *,
    tz_name: str | None = None,
    db: Session | None = None,
) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        if _DISPLAY_FORMAT_RE.match(text):
            return text
    dt = parse_api_datetime(value)
    if dt is None:
        return None
    resolved_tz = tz_name or get_display_timezone(db)
    try:
        local = dt.astimezone(ZoneInfo(resolved_tz))
    except Exception:
        local = dt.astimezone(timezone.utc)
    return local.strftime("%Y-%m-%d %H:%M:%S")
