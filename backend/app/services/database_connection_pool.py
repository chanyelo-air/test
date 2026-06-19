"""目标库连接池 — 按 pool_key 互斥借还，避免多线程共用同一连接。"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from typing import Any, Callable, Generator

_MAX_POOL_SIZE = 32
_POOL_TTL_SECONDS = 300

_pool_store: OrderedDict[str, dict[str, Any]] = OrderedDict()
_pool_lock = threading.Lock()
_key_locks: dict[str, threading.Lock] = {}


def _close_connection(entry: dict[str, Any] | None) -> None:
    if not entry:
        return
    conn = entry.get("conn")
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def _get_key_lock(key: str) -> threading.Lock:
    with _pool_lock:
        lock = _key_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _key_locks[key] = lock
        return lock


def _evict_stale() -> None:
    now = time.time()
    stale = [
        k
        for k, v in list(_pool_store.items())
        if now - v.get("last_used", v.get("created", now)) > _POOL_TTL_SECONDS
    ]
    for k in stale:
        _close_connection(_pool_store.pop(k, None))


def pool_remove(key: str) -> None:
    with _pool_lock:
        _close_connection(_pool_store.pop(key, None))


def pool_clear() -> None:
    with _pool_lock:
        for entry in list(_pool_store.values()):
            _close_connection(entry)
        _pool_store.clear()


@contextmanager
def lease_connection(
    key: str,
    factory: Callable[[], Any],
    *,
    ping: Callable[[Any], None] | None = None,
) -> Generator[Any, None, None]:
    """借还连接：同一 pool_key 同时仅一线程持有。"""
    key_lock = _get_key_lock(key)
    key_lock.acquire()
    conn: Any | None = None
    from_pool = False
    try:
        with _pool_lock:
            _evict_stale()
            entry = _pool_store.get(key)
            if entry:
                conn = entry["conn"]
                from_pool = True
        if conn is not None and ping is not None:
            try:
                ping(conn)
            except Exception:
                pool_remove(key)
                conn = None
                from_pool = False
        if conn is None:
            conn = factory()
            from_pool = False
        yield conn
    finally:
        if conn is not None:
            with _pool_lock:
                if from_pool:
                    entry = _pool_store.get(key)
                    if entry and entry.get("conn") is conn:
                        entry["last_used"] = time.time()
                        _pool_store.move_to_end(key)
                else:
                    while len(_pool_store) >= _MAX_POOL_SIZE:
                        oldest_key, oldest_val = next(iter(_pool_store.items()))
                        _close_connection(oldest_val)
                        del _pool_store[oldest_key]
                    _pool_store[key] = {
                        "conn": conn,
                        "created": time.time(),
                        "last_used": time.time(),
                    }
        key_lock.release()
