"""平台容量规划：100 并发用户目标与部署自检（支持 SQLite / PostgreSQL 平台库）。"""
from __future__ import annotations

import logging
import os
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

TARGET_CONCURRENT_USERS = 100

# SQLite 平台库（单 Worker，生产/开发通用）
SQLITE_DB_QUERY_DEFAULTS = {
    "db_query_global_concurrency": 8,
    "db_query_instance_concurrency": 3,
    "db_query_user_rate_per_minute": 10,
    "db_query_slot_timeout_seconds": 20,
}

SQLITE_PLATFORM_SETTINGS = {
    **SQLITE_DB_QUERY_DEFAULTS,
    "celery_worker_concurrency": 2,
    "celery_worker_replicas": 1,
    "terminal_connect_max_per_ip": 150,
    "terminal_connect_max_per_user": 30,
}

# PostgreSQL 平台库（多 Worker）
POSTGRES_DB_QUERY_DEFAULTS = {
    "db_query_global_concurrency": 30,
    "db_query_instance_concurrency": 8,
    "db_query_user_rate_per_minute": 20,
    "db_query_slot_timeout_seconds": 25,
}

POSTGRES_PLATFORM_SETTINGS = {
    **POSTGRES_DB_QUERY_DEFAULTS,
    "celery_worker_concurrency": 4,
    "celery_worker_replicas": 2,
    "terminal_connect_max_per_ip": 150,
    "terminal_connect_max_per_user": 30,
}


def is_sqlite_platform() -> bool:
    return settings.database_url.strip().lower().startswith("sqlite")


def get_recommended_settings() -> dict[str, int]:
    return dict(SQLITE_PLATFORM_SETTINGS if is_sqlite_platform() else POSTGRES_PLATFORM_SETTINGS)


# 兼容旧引用
RECOMMENDED_100_USER_SETTINGS = SQLITE_PLATFORM_SETTINGS


def get_uvicorn_workers() -> int:
    try:
        return max(1, int(os.environ.get("UVICORN_WORKERS", "1") or "1"))
    except ValueError:
        return 1


def get_db_query_guard_defaults() -> dict[str, int]:
    return dict(SQLITE_DB_QUERY_DEFAULTS if is_sqlite_platform() else POSTGRES_DB_QUERY_DEFAULTS)


def get_sqlalchemy_pool_kwargs() -> dict[str, Any]:
    """PostgreSQL 连接池：总连接数 ≈ workers × (pool_size + max_overflow)。"""
    if is_sqlite_platform():
        return {}
    workers = get_uvicorn_workers()
    per_worker_cap = max(12, min(25, 80 // workers))
    pool_size = max(5, per_worker_cap // 2)
    max_overflow = max(5, per_worker_cap - pool_size)
    return {
        "pool_size": pool_size,
        "max_overflow": max_overflow,
        "pool_timeout": 30,
        "pool_recycle": 1800,
    }


def log_capacity_warnings() -> None:
    workers = get_uvicorn_workers()
    if is_sqlite_platform():
        if workers > 1:
            logger.warning(
                "SQLite 平台库：UVICORN_WORKERS=%s 可能导致写锁冲突，生产请设为 1。",
                workers,
            )
        else:
            logger.info(
                "SQLite 生产模式：目标 %s 并发用户 | UVICORN_WORKERS=1 | "
                "SQL 限流 %s/%s | Celery 建议并发 2、副本 1",
                TARGET_CONCURRENT_USERS,
                SQLITE_DB_QUERY_DEFAULTS["db_query_global_concurrency"],
                SQLITE_DB_QUERY_DEFAULTS["db_query_instance_concurrency"],
            )
        return
    if workers < 4:
        logger.warning(
            "PostgreSQL 模式 UVICORN_WORKERS=%s，100 并发用户建议 ≥4。",
            workers,
        )
    pool = get_sqlalchemy_pool_kwargs()
    total_pool = workers * (pool["pool_size"] + pool["max_overflow"])
    logger.info(
        "PostgreSQL 生产模式：目标 %s 用户 | workers=%s | 最大 DB 连接≈%s",
        TARGET_CONCURRENT_USERS,
        workers,
        total_pool,
    )


def get_capacity_health() -> dict[str, Any]:
    workers = get_uvicorn_workers()
    pool = get_sqlalchemy_pool_kwargs()
    per_worker = (pool.get("pool_size", 0) + pool.get("max_overflow", 0)) if pool else 0
    warnings: list[str] = []
    notes: list[str] = []
    if is_sqlite_platform():
        notes.append("当前为 SQLite 平台库（生产可用，需 UVICORN_WORKERS=1 + Redis）")
        if workers > 1:
            warnings.append("SQLite 模式 UVICORN_WORKERS 必须为 1")
        elif workers == 1:
            notes.append("100 人同时在线：请确保已启用 Redis，并按全局设置中的 SQLite 推荐值配置限流")
    elif workers < 4:
        warnings.append(f"PostgreSQL 模式 UVICORN_WORKERS={workers}，100 并发用户建议 ≥4")
    return {
        "target_concurrent_users": TARGET_CONCURRENT_USERS,
        "platform_db": "sqlite" if is_sqlite_platform() else "postgresql",
        "uvicorn_workers": workers,
        "sqlalchemy_pool_per_worker": pool or None,
        "estimated_max_db_connections": workers * per_worker if per_worker else None,
        "recommended": get_recommended_settings(),
        "notes": notes,
        "warnings": warnings,
    }
