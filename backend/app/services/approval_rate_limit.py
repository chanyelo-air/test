"""发布审批验证码失败限速（Redis 滑动窗口；无 Redis 时内存兜底）。

维度：
- run + user：单用户针对单发布单
- run + ip：单 IP 针对单发布单
- ip：单 IP 全局（跨发布单）
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from threading import Lock

logger = logging.getLogger(__name__)

_WINDOW_SECONDS = 300
_MAX_FAILURES_RUN_USER = 5
_MAX_FAILURES_RUN_IP = 5
_MAX_FAILURES_IP = 5
_REDIS_PREFIX = "approval_fail:"

_lock = Lock()
_failures: dict[str, list[float]] = defaultdict(list)


def _normalize_ip(client_ip: str | None) -> str:
    ip = (client_ip or "unknown").strip()
    return ip or "unknown"


def _get_redis():
    from app.services.redis_lock import _get_redis as get_client

    return get_client()


def _redis_key(scope: str, identity: str) -> str:
    return f"{_REDIS_PREFIX}{scope}:{identity}"


def _memory_key(scope: str, identity: str) -> str:
    return f"{scope}:{identity}"


def _prune_memory(key: str, now: float) -> list[float]:
    recent = [t for t in _failures[key] if now - t < _WINDOW_SECONDS]
    _failures[key] = recent
    return recent


def _failure_count(scope: str, identity: str) -> int:
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = _redis_key(scope, identity)
            redis.zremrangebyscore(rk, 0, now - _WINDOW_SECONDS)
            return int(redis.zcard(rk))
        except Exception:
            logger.warning("approval rate limit redis read failed, using memory fallback", exc_info=True)
    with _lock:
        return len(_prune_memory(_memory_key(scope, identity), time.time()))


def _record_failure(scope: str, identity: str) -> None:
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = _redis_key(scope, identity)
            redis.zadd(rk, {f"{now:.6f}": now})
            redis.expire(rk, _WINDOW_SECONDS + 60)
            return
        except Exception:
            logger.warning("approval rate limit redis write failed, using memory fallback", exc_info=True)
    now = time.time()
    key = _memory_key(scope, identity)
    with _lock:
        _prune_memory(key, now)
        _failures[key].append(now)


def _clear_failures(scope: str, identity: str) -> None:
    redis = _get_redis()
    if redis:
        try:
            redis.delete(_redis_key(scope, identity))
        except Exception:
            logger.warning("approval rate limit redis clear failed", exc_info=True)
    with _lock:
        _failures.pop(_memory_key(scope, identity), None)


def is_approval_allowed(run_id: int, user_id: int, client_ip: str | None = None) -> bool:
    ip = _normalize_ip(client_ip)
    if _failure_count("run_user", f"{run_id}:{user_id}") >= _MAX_FAILURES_RUN_USER:
        return False
    if _failure_count("run_ip", f"{run_id}:{ip}") >= _MAX_FAILURES_RUN_IP:
        return False
    if _failure_count("ip", ip) >= _MAX_FAILURES_IP:
        return False
    return True


def record_approval_failure(run_id: int, user_id: int, client_ip: str | None = None) -> None:
    ip = _normalize_ip(client_ip)
    _record_failure("run_user", f"{run_id}:{user_id}")
    _record_failure("run_ip", f"{run_id}:{ip}")
    _record_failure("ip", ip)


def clear_approval_failures(run_id: int, user_id: int, client_ip: str | None = None) -> None:
    ip = _normalize_ip(client_ip)
    _clear_failures("run_user", f"{run_id}:{user_id}")
    _clear_failures("run_ip", f"{run_id}:{ip}")
