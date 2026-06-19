"""数据库查询并发控流、限流与运行指标（SQLite 单 Worker 场景）。"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from typing import Generator

from sqlalchemy.orm import Session

from app.config.platform_capacity import get_db_query_guard_defaults

logger = logging.getLogger(__name__)

_platform_defaults = get_db_query_guard_defaults()
DEFAULT_GLOBAL_QUERY_CONCURRENCY = _platform_defaults["db_query_global_concurrency"]
DEFAULT_PER_INSTANCE_CONCURRENCY = _platform_defaults["db_query_instance_concurrency"]
DEFAULT_USER_QUERY_RATE_PER_MINUTE = _platform_defaults["db_query_user_rate_per_minute"]
DEFAULT_QUERY_SLOT_TIMEOUT_SEC = _platform_defaults["db_query_slot_timeout_seconds"]

_DB_QUERY_SETTING_KEYS = (
    "db_query_global_concurrency",
    "db_query_instance_concurrency",
    "db_query_user_rate_per_minute",
    "db_query_slot_timeout_seconds",
)


class _AdjustableLimiter:
    """可动态调整上限的并发计数器。"""

    def __init__(self, limit: int) -> None:
        self._limit = max(1, limit)
        self._active = 0
        self._cond = threading.Condition()

    def set_limit(self, limit: int) -> None:
        with self._cond:
            self._limit = max(1, limit)
            self._cond.notify_all()

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def active(self) -> int:
        with self._cond:
            return self._active

    def acquire(self, timeout: float) -> bool:
        deadline = time.time() + timeout
        with self._cond:
            while self._active >= self._limit:
                remaining = deadline - time.time()
                if remaining <= 0:
                    return False
                self._cond.wait(remaining)
            self._active += 1
            return True

    def release(self) -> None:
        with self._cond:
            self._active = max(0, self._active - 1)
            self._cond.notify()


_config_lock = threading.Lock()
_config: dict[str, int] | None = None
_global_limiter = _AdjustableLimiter(DEFAULT_GLOBAL_QUERY_CONCURRENCY)
_instance_limiters: dict[int, _AdjustableLimiter] = {}
_instance_limiter_lock = threading.Lock()

_rate_lock = threading.Lock()
_user_events: dict[str, list[float]] = defaultdict(list)
_QUERY_RATE_REDIS_PREFIX = "db_query_rate:"

_stats_lock = threading.Lock()
_stats = {
    "active_queries": 0,
    "rejected_concurrency": 0,
    "rejected_rate_limit": 0,
    "total_executed": 0,
}


class QueryConcurrencyError(Exception):
    """查询并发槽位已满。"""


class QueryRateLimitError(Exception):
    """用户查询过于频繁。"""


def _coerce_guard_int(key: str, raw: object, default: int, lo: int, hi: int) -> int:
    try:
        val = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(lo, min(val, hi))


def _load_guard_config_from_defaults() -> dict[str, int]:
    from app.config.platform_capacity import get_db_query_guard_defaults
    from app.services.system_settings_service import DEFAULTS, load_bootstrap_file

    bootstrap = load_bootstrap_file()
    platform_defaults = get_db_query_guard_defaults()
    return {
        "db_query_global_concurrency": _coerce_guard_int(
            "db_query_global_concurrency",
            bootstrap.get("db_query_global_concurrency")
            or DEFAULTS.get("db_query_global_concurrency")
            or platform_defaults["db_query_global_concurrency"],
            platform_defaults["db_query_global_concurrency"],
            1,
            100,
        ),
        "db_query_instance_concurrency": _coerce_guard_int(
            "db_query_instance_concurrency",
            bootstrap.get("db_query_instance_concurrency")
            or DEFAULTS.get("db_query_instance_concurrency")
            or platform_defaults["db_query_instance_concurrency"],
            platform_defaults["db_query_instance_concurrency"],
            1,
            50,
        ),
        "db_query_user_rate_per_minute": _coerce_guard_int(
            "db_query_user_rate_per_minute",
            bootstrap.get("db_query_user_rate_per_minute")
            or DEFAULTS.get("db_query_user_rate_per_minute")
            or platform_defaults["db_query_user_rate_per_minute"],
            platform_defaults["db_query_user_rate_per_minute"],
            1,
            120,
        ),
        "db_query_slot_timeout_seconds": _coerce_guard_int(
            "db_query_slot_timeout_seconds",
            bootstrap.get("db_query_slot_timeout_seconds")
            or DEFAULTS.get("db_query_slot_timeout_seconds")
            or platform_defaults["db_query_slot_timeout_seconds"],
            platform_defaults["db_query_slot_timeout_seconds"],
            5,
            120,
        ),
    }


def _load_guard_config_from_db(db: Session) -> dict[str, int]:
    from app.services.system_settings_service import resolve_setting

    cfg: dict[str, int] = {}
    bounds = {
        "db_query_global_concurrency": (DEFAULT_GLOBAL_QUERY_CONCURRENCY, 1, 100),
        "db_query_instance_concurrency": (DEFAULT_PER_INSTANCE_CONCURRENCY, 1, 50),
        "db_query_user_rate_per_minute": (DEFAULT_USER_QUERY_RATE_PER_MINUTE, 1, 120),
        "db_query_slot_timeout_seconds": (DEFAULT_QUERY_SLOT_TIMEOUT_SEC, 5, 120),
    }
    for key, (default, lo, hi) in bounds.items():
        val, _ = resolve_setting(key, db=db)
        cfg[key] = _coerce_guard_int(key, val, default, lo, hi)
    return cfg


def _apply_guard_config(cfg: dict[str, int]) -> None:
    global _config
    with _config_lock:
        _config = dict(cfg)
    _global_limiter.set_limit(cfg["db_query_global_concurrency"])
    with _instance_limiter_lock:
        inst_limit = cfg["db_query_instance_concurrency"]
        for limiter in _instance_limiters.values():
            limiter.set_limit(inst_limit)


def reload_query_guard_settings(db: Session | None = None) -> None:
    """从 DB 或 system_config.json 重新加载限流阈值（保存全局设置后调用）。"""
    try:
        if db is not None:
            cfg = _load_guard_config_from_db(db)
        else:
            cfg = _load_guard_config_from_defaults()
        _apply_guard_config(cfg)
    except Exception:
        logger.exception("reload db query guard settings failed")


def invalidate_query_guard_settings() -> None:
    global _config
    with _config_lock:
        _config = None


def _guard_config() -> dict[str, int]:
    global _config
    with _config_lock:
        if _config is not None:
            return _config
    cfg = _load_guard_config_from_defaults()
    _apply_guard_config(cfg)
    return cfg


def _instance_limiter(instance_id: int) -> _AdjustableLimiter:
    cfg = _guard_config()
    with _instance_limiter_lock:
        limiter = _instance_limiters.get(instance_id)
        if limiter is None:
            limiter = _AdjustableLimiter(cfg["db_query_instance_concurrency"])
            _instance_limiters[instance_id] = limiter
        else:
            limiter.set_limit(cfg["db_query_instance_concurrency"])
        return limiter


def _prune_user_events(user_id: int, now: float) -> int:
    key = str(user_id)
    redis = _get_redis()
    if redis:
        try:
            rk = f"{_QUERY_RATE_REDIS_PREFIX}{key}"
            redis.zremrangebyscore(rk, 0, now - 60.0)
            return int(redis.zcard(rk))
        except Exception:
            logger.warning("db query rate limit redis read failed, using memory fallback", exc_info=True)
    recent = [t for t in _user_events[key] if now - t < 60.0]
    _user_events[key] = recent
    return len(recent)


def _get_redis():
    from app.services.redis_lock import _get_redis as get_client

    return get_client()


def check_user_query_rate(user_id: int | None) -> None:
    if user_id is None:
        return
    cfg = _guard_config()
    limit = cfg["db_query_user_rate_per_minute"]
    now = time.time()
    key = str(user_id)
    redis = _get_redis()
    with _rate_lock:
        count = _prune_user_events(user_id, now)
        if count >= limit:
            with _stats_lock:
                _stats["rejected_rate_limit"] += 1
            raise QueryRateLimitError(f"查询过于频繁（每分钟最多 {limit} 次），请稍后再试")
        if redis:
            try:
                rk = f"{_QUERY_RATE_REDIS_PREFIX}{key}"
                redis.zadd(rk, {f"{now:.6f}": now})
                redis.expire(rk, 90)
            except Exception:
                logger.warning("db query rate limit redis write failed, using memory fallback", exc_info=True)
                _user_events[key].append(now)
        else:
            _user_events[key].append(now)


@contextmanager
def acquire_query_slot(instance_id: int, user_id: int | None) -> Generator[None, None, None]:
    cfg = _guard_config()
    timeout = float(cfg["db_query_slot_timeout_seconds"])
    check_user_query_rate(user_id)
    acquired_global = _global_limiter.acquire(timeout)
    if not acquired_global:
        with _stats_lock:
            _stats["rejected_concurrency"] += 1
        raise QueryConcurrencyError("系统查询并发已满，请稍后再试")
    inst_limiter = _instance_limiter(instance_id)
    acquired_inst = inst_limiter.acquire(timeout)
    if not acquired_inst:
        _global_limiter.release()
        with _stats_lock:
            _stats["rejected_concurrency"] += 1
        raise QueryConcurrencyError("该数据库实例查询并发已满，请稍后再试")
    with _stats_lock:
        _stats["active_queries"] += 1
    try:
        yield
    finally:
        with _stats_lock:
            _stats["active_queries"] = max(0, _stats["active_queries"] - 1)
            _stats["total_executed"] += 1
        inst_limiter.release()
        _global_limiter.release()


def get_query_guard_stats() -> dict[str, int]:
    cfg = _guard_config()
    with _stats_lock:
        out = dict(_stats)
    out["global_limit"] = cfg["db_query_global_concurrency"]
    out["instance_limit"] = cfg["db_query_instance_concurrency"]
    out["user_rate_per_minute"] = cfg["db_query_user_rate_per_minute"]
    return out
