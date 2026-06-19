"""SQL 工单定时执行调度。"""

from __future__ import annotations

import logging
import threading

from app.core.database import SessionLocal
from app.services.sql_request_service import run_due_sql_tickets

logger = logging.getLogger(__name__)

_stop = threading.Event()
_thread: threading.Thread | None = None


def _loop() -> None:
    while not _stop.is_set():
        try:
            db = SessionLocal()
            try:
                n = run_due_sql_tickets(db)
                if n:
                    logger.info("executed %s scheduled sql ticket(s)", n)
            finally:
                db.close()
        except Exception:
            logger.exception("sql request scheduler tick failed")
        _stop.wait(30)


def start_sql_request_scheduler() -> None:
    global _thread
    if _thread and _thread.is_alive():
        return
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="sql-request-scheduler", daemon=True)
    _thread.start()


def stop_sql_request_scheduler() -> None:
    _stop.set()
    global _thread
    if _thread:
        _thread.join(timeout=5)
        _thread = None
