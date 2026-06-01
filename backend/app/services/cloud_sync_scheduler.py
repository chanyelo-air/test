"""云主机自动同步调度：按全局配置的间隔执行「自动」类型规则。"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from app.core.database import SessionLocal
from app.models import CloudSyncMode, CloudSyncRule, SystemSetting
from app.services.cmdb_service import CmdbServiceError, execute_cloud_sync_rule
from app.services.system_settings_service import get_cached

logger = logging.getLogger(__name__)

_TICK_KEY = "cloud_sync_last_tick_at"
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


def run_auto_sync_tick(*, force: bool = False) -> int:
    """执行一轮自动同步，返回成功执行的规则数。"""
    db = SessionLocal()
    executed = 0
    try:
        if not bool(get_cached("cloud_sync_auto_enabled", db)):
            return 0
        try:
            interval = int(get_cached("cloud_sync_auto_interval_minutes", db) or 60)
        except (TypeError, ValueError):
            interval = 60
        interval = max(5, min(interval, 1440))

        if not force and not _should_run(db, interval):
            return 0

        rules = (
            db.query(CloudSyncRule)
            .filter(
                CloudSyncRule.sync_mode == CloudSyncMode.AUTO,
                CloudSyncRule.is_enabled.is_(True),
            )
            .order_by(CloudSyncRule.id.asc())
            .all()
        )
        for rule in rules:
            try:
                execute_cloud_sync_rule(db, rule)
                executed += 1
                logger.info("cloud auto sync rule %s (%s) ok", rule.id, rule.name)
            except CmdbServiceError as exc:
                logger.warning("cloud auto sync rule %s failed: %s", rule.id, exc)
            except Exception:
                logger.exception("cloud auto sync rule %s failed", rule.id)

        _mark_tick(db)
        return executed
    finally:
        db.close()


def _loop() -> None:
    while not _stop.is_set():
        try:
            run_auto_sync_tick()
        except Exception:
            logger.exception("cloud sync scheduler tick failed")
        _stop.wait(60)


def start_cloud_sync_scheduler() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="cloud-sync-scheduler", daemon=True)
    _thread.start()
    logger.info("cloud sync scheduler started")


def stop_cloud_sync_scheduler() -> None:
    _stop.set()
