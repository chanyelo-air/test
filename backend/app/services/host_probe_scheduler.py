"""CMDB 主机探活定时调度。"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from app.core.database import SessionLocal
from app.models import SystemSetting
from app.services.host_probe_service import HOST_PROBE_METHOD, probe_all_hosts, probe_timeout_seconds
from app.services.system_settings_service import get_cached

logger = logging.getLogger(__name__)

_TICK_KEY = "host_probe_last_tick_at"
_stop = threading.Event()
_thread: threading.Thread | None = None


def _parse_dt(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _should_run(db, interval_minutes: int) -> bool:
    last = _parse_dt(str(get_cached(_TICK_KEY, db) or ""))
    if not last:
        return True
    elapsed = (datetime.now(timezone.utc) - last).total_seconds()
    return elapsed >= interval_minutes * 60


def _mark_tick(db) -> None:
    now = datetime.now(timezone.utc).isoformat()
    row = db.query(SystemSetting).filter(SystemSetting.key == _TICK_KEY).first()
    if row:
        row.value = now
    else:
        db.add(SystemSetting(key=_TICK_KEY, value=now, is_secret=False))
    db.commit()


def run_host_probe_tick(*, force: bool = False) -> dict:
    db = SessionLocal()
    try:
        if not bool(get_cached("host_probe_enabled", db)):
            return {"probed": 0, "online": 0, "offline": 0}
        try:
            interval = int(get_cached("host_probe_interval_minutes", db) or 5)
        except (TypeError, ValueError):
            interval = 5
        interval = max(1, min(interval, 1440))

        if not force and not _should_run(db, interval):
            return {"probed": 0, "online": 0, "offline": 0}

        timeout = probe_timeout_seconds(db)
        summary = probe_all_hosts(db, method=HOST_PROBE_METHOD, timeout=timeout)
        _mark_tick(db)
        logger.info(
            "host probe tick done: total=%s online=%s offline=%s",
            summary["total"],
            summary["online"],
            summary["offline"],
        )
        return {
            "probed": summary["total"],
            "online": summary["online"],
            "offline": summary["offline"],
        }
    finally:
        db.close()


def _loop() -> None:
    while not _stop.is_set():
        try:
            run_host_probe_tick()
        except Exception:
            logger.exception("host probe scheduler tick failed")
        _stop.wait(60)


def start_host_probe_scheduler() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="host-probe-scheduler", daemon=True)
    _thread.start()
    logger.info("host probe scheduler started")


def stop_host_probe_scheduler() -> None:
    _stop.set()
