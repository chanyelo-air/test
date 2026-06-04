"""WebSSH 并发会话登记：Redis 优先，单机内存兜底。"""

from __future__ import annotations

import threading
import uuid

from app.services.redis_lock import _get_redis

_local_sessions: dict[int, set[str]] = {}
_local_lock = threading.Lock()


def _session_key_ttl(idle_seconds: int) -> int:
    base = max(idle_seconds, 3600)
    return min(base + 300, 86400)


def _user_set_key(user_id: int) -> str:
    return f"terminal:sessions:user:{user_id}"


def _session_entry_key(session_id: str) -> str:
    return f"terminal:session:{session_id}"


def _cleanup_stale_redis(redis, user_key: str) -> None:
    members = redis.smembers(user_key)
    if not members:
        return
    for sid in members:
        if not redis.exists(_session_entry_key(sid)):
            redis.srem(user_key, sid)


def try_acquire(user_id: int, max_sessions: int, *, idle_seconds: int = 0) -> str | None:
    """登记会话；超过并发上限时返回 None。"""
    session_id = uuid.uuid4().hex
    redis = _get_redis()
    if redis:
        user_key = _user_set_key(user_id)
        _cleanup_stale_redis(redis, user_key)
        if max_sessions > 0 and redis.scard(user_key) >= max_sessions:
            return None
        ttl = _session_key_ttl(idle_seconds)
        pipe = redis.pipeline()
        pipe.sadd(user_key, session_id)
        pipe.setex(_session_entry_key(session_id), ttl, str(user_id))
        pipe.execute()
        return session_id

    with _local_lock:
        active = _local_sessions.setdefault(user_id, set())
        if max_sessions > 0 and len(active) >= max_sessions:
            return None
        active.add(session_id)
        return session_id


def release(user_id: int, session_id: str | None) -> None:
    if not session_id:
        return
    redis = _get_redis()
    if redis:
        redis.srem(_user_set_key(user_id), session_id)
        redis.delete(_session_entry_key(session_id))
        return
    with _local_lock:
        active = _local_sessions.get(user_id)
        if not active:
            return
        active.discard(session_id)
        if not active:
            _local_sessions.pop(user_id, None)


def touch(user_id: int, session_id: str | None, idle_seconds: int) -> None:
    """用户有操作时刷新 Redis 会话键 TTL，便于进程异常退出后自动清理。"""
    if not session_id or idle_seconds <= 0:
        return
    redis = _get_redis()
    if not redis:
        return
    redis.expire(_session_entry_key(session_id), _session_key_ttl(idle_seconds))
