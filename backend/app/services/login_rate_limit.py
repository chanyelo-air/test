"""登录失败限速（Redis 滑动窗口，按 IP + 用户名；无 Redis 时进程内内存兜底）。"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from threading import Lock

logger = logging.getLogger(__name__)

CAPTCHA_THRESHOLD = 3
_WINDOW_SECONDS = 300
_MAX_FAILURES = 10
_REDIS_KEY_PREFIX = "login_fail:"
_CAPTCHA_ISSUE_WINDOW = 60
_CAPTCHA_ISSUE_MAX_PER_IP = 30
_CAPTCHA_ISSUE_REDIS_PREFIX = "login_captcha_issue:"

_lock = Lock()
_failures: dict[str, list[float]] = defaultdict(list)
_captcha_issue_memory: dict[str, list[float]] = defaultdict(list)


class CaptchaIssueRateLimitError(Exception):
    """验证码签发过于频繁。"""


def _storage_key(client_ip: str, username: str) -> str:
    return f"{client_ip}:{username.strip().lower()}"


def _redis_key(client_ip: str, username: str) -> str:
    return f"{_REDIS_KEY_PREFIX}{_storage_key(client_ip, username)}"


def _get_redis():
    from app.services.redis_lock import _get_redis as get_client

    return get_client()


def _prune_memory(k: str, now: float) -> list[float]:
    recent = [t for t in _failures[k] if now - t < _WINDOW_SECONDS]
    _failures[k] = recent
    return recent


def _failure_count(client_ip: str, username: str) -> int:
    k = _storage_key(client_ip, username)
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = _redis_key(client_ip, username)
            redis.zremrangebyscore(rk, 0, now - _WINDOW_SECONDS)
            return int(redis.zcard(rk))
        except Exception:
            logger.warning("login rate limit redis read failed, using memory fallback", exc_info=True)
    with _lock:
        return len(_prune_memory(k, time.time()))


def get_failure_count(client_ip: str, username: str) -> int:
    return _failure_count(client_ip, username)


def is_captcha_required(client_ip: str, username: str) -> bool:
    return get_failure_count(client_ip, username) >= CAPTCHA_THRESHOLD


def is_login_allowed(client_ip: str, username: str) -> bool:
    return _failure_count(client_ip, username) < _MAX_FAILURES


def record_login_failure(client_ip: str, username: str) -> None:
    k = _storage_key(client_ip, username)
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = _redis_key(client_ip, username)
            redis.zadd(rk, {f"{now:.6f}": now})
            redis.expire(rk, _WINDOW_SECONDS + 60)
            return
        except Exception:
            logger.warning("login rate limit redis write failed, using memory fallback", exc_info=True)
    now = time.time()
    with _lock:
        _prune_memory(k, now)
        _failures[k].append(now)


def clear_login_failures(client_ip: str, username: str) -> None:
    k = _storage_key(client_ip, username)
    redis = _get_redis()
    if redis:
        try:
            redis.delete(_redis_key(client_ip, username))
        except Exception:
            logger.warning("login rate limit redis clear failed", exc_info=True)
    with _lock:
        _failures.pop(k, None)


def _captcha_issue_count(client_ip: str) -> int:
    ip = (client_ip or "unknown").strip()
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = f"{_CAPTCHA_ISSUE_REDIS_PREFIX}{ip}"
            redis.zremrangebyscore(rk, 0, now - _CAPTCHA_ISSUE_WINDOW)
            return int(redis.zcard(rk))
        except Exception:
            logger.warning("captcha issue rate limit redis read failed, using memory fallback", exc_info=True)
    with _lock:
        recent = [t for t in _captcha_issue_memory[ip] if time.time() - t < _CAPTCHA_ISSUE_WINDOW]
        _captcha_issue_memory[ip] = recent
        return len(recent)


def check_captcha_issue_allowed(client_ip: str) -> None:
    """按 IP 限制验证码签发频率。"""
    if _captcha_issue_count(client_ip) >= _CAPTCHA_ISSUE_MAX_PER_IP:
        raise CaptchaIssueRateLimitError("验证码请求过于频繁，请稍后再试")


def record_captcha_issue(client_ip: str) -> None:
    ip = (client_ip or "unknown").strip()
    redis = _get_redis()
    if redis:
        try:
            now = time.time()
            rk = f"{_CAPTCHA_ISSUE_REDIS_PREFIX}{ip}"
            redis.zadd(rk, {f"{now:.6f}": now})
            redis.expire(rk, _CAPTCHA_ISSUE_WINDOW + 30)
            return
        except Exception:
            logger.warning("captcha issue rate limit redis write failed, using memory fallback", exc_info=True)
    now = time.time()
    with _lock:
        recent = [t for t in _captcha_issue_memory[ip] if now - t < _CAPTCHA_ISSUE_WINDOW]
        recent.append(now)
        _captcha_issue_memory[ip] = recent
