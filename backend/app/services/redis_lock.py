import threading
from contextlib import contextmanager
from typing import Generator

from app.core.database import SessionLocal


_redis_client = None
_local_locks: dict[str, threading.Lock] = {}
_local_guard = threading.Lock()


def reset_redis_client() -> None:
    global _redis_client
    _redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is not None:
        return _redis_client
    db = SessionLocal()
    try:
        from app.services.system_settings_service import get_cached, redis_configured

        if not redis_configured(db):
            return None
        url = str(get_cached("redis_url", db) or "").strip()
        if not url:
            return None
        import redis

        client = redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        client.ping()
        _redis_client = client
        return client
    except Exception:
        return None
    finally:
        db.close()


def _lock_ttl() -> int:
    db = SessionLocal()
    try:
        from app.services.system_settings_service import get_cached

        return int(get_cached("pipeline_lock_ttl_seconds", db) or 1800)
    finally:
        db.close()


@contextmanager
def pipeline_lock(project_id: int, app_id: int) -> Generator[None, None, None]:
    key = f"lock:pipeline:project_{project_id}:app_{app_id}"
    redis = _get_redis()
    token = None
    if redis:
        token = redis.set(key, "1", nx=True, ex=_lock_ttl())
        if not token:
            raise RuntimeError("该应用正在发布中，请稍后再试")
        try:
            yield
        finally:
            redis.delete(key)
    else:
        with _local_guard:
            if key not in _local_locks:
                _local_locks[key] = threading.Lock()
            lock = _local_locks[key]
        if not lock.acquire(blocking=False):
            raise RuntimeError("该应用正在发布中，请稍后再试")
        try:
            yield
        finally:
            lock.release()


def _broker_reachable(db) -> bool:
    from app.services.system_settings_service import get_cached

    url = str(get_cached("celery_broker_url", db) or "").strip()
    if not url:
        url = str(get_cached("redis_url", db) or "").strip()
    if not url:
        return False
    try:
        import redis

        client = redis.from_url(
            url,
            decode_responses=True,
            socket_connect_timeout=2,
            socket_timeout=2,
        )
        client.ping()
        return True
    except Exception:
        return False


def celery_available() -> bool:
    db = SessionLocal()
    try:
        from app.services.system_settings_service import get_cached, redis_configured

        if not bool(get_cached("pipeline_use_celery", db)):
            return False
        return redis_configured(db) and _get_redis() is not None and _broker_reachable(db)
    finally:
        db.close()


def celery_worker_ready() -> bool:
    """Broker 可用且至少有一个 Worker 在线响应 ping。"""
    if not celery_available():
        return False
    try:
        from app.tasks.celery_app import apply_celery_config, celery_app

        apply_celery_config()
        ping = celery_app.control.inspect(timeout=5).ping()
        return bool(ping)
    except Exception:
        return False


def is_pipeline_locked(project_id: int, app_id: int) -> bool:
    key = f"lock:pipeline:project_{project_id}:app_{app_id}"
    redis = _get_redis()
    if redis:
        return bool(redis.exists(key))
    with _local_guard:
        lock = _local_locks.get(key)
        return lock is not None and lock.locked()


def release_pipeline_lock(project_id: int, app_id: int) -> None:
    """释放发布锁（取消任务或运维清理时使用）。"""
    key = f"lock:pipeline:project_{project_id}:app_{app_id}"
    redis = _get_redis()
    if redis:
        redis.delete(key)
    with _local_guard:
        lock = _local_locks.get(key)
        if lock is not None and lock.locked():
            lock.release()


def claim_once(key: str, *, ttl_seconds: int = 86400) -> bool:
    """Redis SETNX 去重；无 Redis 时返回 True 由调用方自行去重。"""
    redis = _get_redis()
    if not redis:
        return True
    try:
        return bool(redis.set(key, "1", nx=True, ex=ttl_seconds))
    except Exception:
        return True
