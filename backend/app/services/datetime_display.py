"""面向通知/展示的本地时间格式化（存储仍为 UTC）。"""

from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

DEFAULT_DISPLAY_TZ = "Asia/Shanghai"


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
    if text.endswith("Z"):
        text = f"{text[:-1]}+00:00"
    elif "T" in text and "+" not in text[10:] and not text.endswith("Z"):
        # 无时区后缀的 ISO → 按 UTC
        text = f"{text}+00:00"
    elif " " in text and "T" not in text and "+" not in text:
        text = f"{text.replace(' ', 'T')}+00:00"
    try:
        return ensure_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def format_display_datetime(
    value: datetime | str | None,
    *,
    tz_name: str = DEFAULT_DISPLAY_TZ,
) -> str | None:
    dt = parse_api_datetime(value)
    if dt is None:
        return None
    try:
        local = dt.astimezone(ZoneInfo(tz_name))
    except Exception:
        local = dt.astimezone(timezone.utc)
    return local.strftime("%Y-%m-%d %H:%M:%S")
