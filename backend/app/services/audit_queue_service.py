"""审计日志异步批量写入 — 减轻 SQLite 同步写锁压力。"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any

logger = logging.getLogger(__name__)

_BATCH_SIZE = 20
_FLUSH_INTERVAL_SEC = 0.5
_MAX_QUEUE = 10_000

_queue: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=_MAX_QUEUE)
_stop = threading.Event()
_worker: threading.Thread | None = None
_worker_lock = threading.Lock()


def _flush_batch(batch: list[dict[str, Any]]) -> None:
    if not batch:
        return
    from app.core.database import SessionLocal
    from app.models import AuditLog
    from app.services.audit_service import sanitize_detail_for_storage

    db = SessionLocal()
    try:
        for item in batch:
            detail = dict(item.get("detail") or {})
            actor_username = item.get("actor_username")
            if actor_username:
                detail.setdefault("actor_username", actor_username)
            db.add(
                AuditLog(
                    user_id=item.get("user_id"),
                    action=item["action"],
                    resource_type=item.get("resource_type"),
                    resource_id=item.get("resource_id"),
                    project_id=item.get("project_id"),
                    host_id=item.get("host_id"),
                    detail=sanitize_detail_for_storage(detail),
                    ip_address=item.get("ip_address"),
                )
            )
        db.commit()
    except Exception:
        logger.exception("audit queue flush failed (%s items)", len(batch))
        db.rollback()
    finally:
        db.close()


def _worker_loop() -> None:
    batch: list[dict[str, Any]] = []
    last_flush = time.time()
    while not _stop.is_set():
        try:
            item = _queue.get(timeout=_FLUSH_INTERVAL_SEC)
            batch.append(item)
            _queue.task_done()
        except queue.Empty:
            pass
        now = time.time()
        if batch and (len(batch) >= _BATCH_SIZE or now - last_flush >= _FLUSH_INTERVAL_SEC):
            _flush_batch(batch)
            batch = []
            last_flush = now
    if batch:
        _flush_batch(batch)


def start_audit_queue_worker() -> None:
    global _worker
    with _worker_lock:
        if _worker and _worker.is_alive():
            return
        _stop.clear()
        _worker = threading.Thread(target=_worker_loop, name="audit-queue", daemon=True)
        _worker.start()
        logger.info("audit queue worker started")


def stop_audit_queue_worker() -> None:
    _stop.set()
    global _worker
    with _worker_lock:
        if _worker and _worker.is_alive():
            _worker.join(timeout=3.0)
        _worker = None


def enqueue_audit(**kwargs: Any) -> bool:
    """异步入队审计；队列满时丢弃并返回 False。"""
    start_audit_queue_worker()
    try:
        _queue.put_nowait(kwargs)
        return True
    except queue.Full:
        logger.warning("audit queue full, dropping action=%s", kwargs.get("action"))
        return False
