"""WebSSH WebSocket 连接限速（Redis 滑动窗口；无 Redis 时内存兜底）。"""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from threading import Lock

logger = logging.getLogger(__name__)

_WINDOW_SECONDS = 300
_REDIS_PREFIX = "terminal_connect:"

_lock = Lock()
_events: dict[str, list[float]] = defaultdict(list)
_limits_cache: tuple[int, int] | None = None
_limits_cache_at = 0.0
_LIMITS_TTL_SEC = 30.0


def invalidate_terminal_connect_limits() -> None:
    global _limits_cache
    _limits_cache = None


def _limits() -> tuple[int, int]:
    global _limits_cache, _limits_cache_at
    now = time.time()
    if _limits_cache is not None and now - _limits_cache_at < _LIMITS_TTL_SEC:
        return _limits_cache
    per_ip = 150
    per_user = 30
    try:
        from app.core.database import SessionLocal
        from app.config.platform_capacity import get_recommended_settings

        fallback = get_recommended_settings()
        per_ip = fallback["terminal_connect_max_per_ip"]
        per_user = fallback["terminal_connect_max_per_user"]
        with SessionLocal() as db:
            from app.services.system_settings_service import get_cached

            per_ip = int(get_cached("terminal_connect_max_per_ip", db) or per_ip)
            per_user = int(get_cached("terminal_connect_max_per_user", db) or per_user)
    except Exception:
        logger.debug("terminal connect limits fallback to defaults", exc_info=True)
    result = (max(10, per_ip), max(5, per_user))
    _limits_cache = result
    _limits_cache_at = now
    return result


def _get_redis():
    from app.services.redis_lock import _get_redis as get_client

    return get_client()


def _redis_key(scope: str, identity: str) -> str:
    return f"{_REDIS_PREFIX}{scope}:{identity}"


def _prune_memory(key: str, now: float) -> list[float]:
    recent = [t for t in _events[key] if now - t < _WINDOW_SECONDS]
    _events[key] = recent
    return recent


def _event_count(scope: str, identity: str) -> int:
    key = f"{scope}:{identity}"
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = _redis_key(scope, identity)
            redis.zremrangebyscore(rk, 0, now - _WINDOW_SECONDS)
            return int(redis.zcard(rk))
        except Exception:
            logger.warning("terminal connect rate limit redis read failed", exc_info=True)
    with _lock:
        return len(_prune_memory(key, time.time()))


def _record_event(scope: str, identity: str) -> None:
    key = f"{scope}:{identity}"
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = _redis_key(scope, identity)
            redis.zadd(rk, {f"{now:.6f}": now})
            redis.expire(rk, _WINDOW_SECONDS + 60)
            return
        except Exception:
            logger.warning("terminal connect rate limit redis write failed", exc_info=True)
    now = time.time()
    with _lock:
        _prune_memory(key, now)
        _events[key].append(now)


def is_terminal_connect_allowed(client_ip: str, user_id: int | None = None) -> bool:
    max_per_ip, max_per_user = _limits()
    ip = (client_ip or "unknown").strip() or "unknown"
    if _event_count("ip", ip) >= max_per_ip:
        return False
    if user_id is not None and _event_count("user", str(user_id)) >= max_per_user:
        return False
    return True


def record_terminal_connect(client_ip: str, user_id: int | None = None) -> None:
    ip = (client_ip or "unknown").strip() or "unknown"
    _record_event("ip", ip)
    if user_id is not None:
        _record_event("user", str(user_id))
