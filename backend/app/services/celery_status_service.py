"""Celery 运行状态探测与流水线执行方式判定。"""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy.orm import Session

from app.services.celery_runtime_service import (
    get_celery_worker_concurrency,
    get_celery_worker_replicas,
    get_deploy_diagnostics,
    list_celery_containers,
)
from app.services.redis_lock import _broker_reachable, celery_worker_ready
from app.services.system_settings_service import get_cached, redis_configured

DispatchMode = Literal["celery", "local", "fail"]


def celery_fallback_local_enabled(db: Session) -> bool:
    return bool(get_cached("pipeline_celery_fallback_local", db))


def pipeline_use_celery_enabled(db: Session) -> bool:
    return bool(get_cached("pipeline_use_celery", db))


def inspect_celery_workers() -> tuple[bool, list[dict[str, str]]]:
    try:
        from app.tasks.celery_app import apply_celery_config, celery_app

        apply_celery_config()
        ping = celery_app.control.inspect(timeout=5).ping() or {}
    except Exception:
        return False, []
    workers = [{"name": name, "status": "online"} for name in sorted(ping.keys())]
    return bool(workers), workers


def get_celery_status(db: Session) -> dict[str, Any]:
    enabled = pipeline_use_celery_enabled(db)
    broker_url = bool(str(get_cached("celery_broker_url", db) or "").strip())
    redis_ok = redis_configured(db)
    broker_reachable = _broker_reachable(db) if enabled and redis_ok else False
    if enabled and broker_reachable:
        worker_online, workers = inspect_celery_workers()
    else:
        worker_online, workers = False, []
    fallback_local = celery_fallback_local_enabled(db)

    if not enabled:
        summary = "未启用 Celery，发布与作业在 Backend 本地线程执行。"
    elif not redis_ok:
        summary = "未配置 Redis / Broker，无法使用 Celery。"
    elif not broker_reachable:
        summary = "Broker 不可达，请检查 Redis 与 Celery Broker 地址。"
    elif not worker_online:
        if fallback_local:
            summary = "Worker 未在线；已开启「本地线程回退」，新任务将改由 Backend 执行。"
        else:
            summary = "Worker 未在线；任务将入队等待 Worker（不会 45s 后自动改本地线程）。"
    else:
        summary = f"Celery 正常，{len(workers)} 个 Worker 在线。"

    concurrency = get_celery_worker_concurrency(db)
    replicas = get_celery_worker_replicas(db)
    diag = get_deploy_diagnostics()
    running_count = int(diag.get("running_container_count") or 0)
    container_count = int(diag.get("container_count") or 0)

    if enabled and broker_reachable and running_count < replicas:
        summary = (
            f"配置副本 {replicas}，实际运行容器 {running_count}（共 {container_count} 个 celery 容器记录）。"
            "请保存后点击「应用 Celery 配置」，并确认 backend 已挂载 docker.sock 与 .env。"
        )
    elif enabled and broker_reachable and worker_online:
        summary = (
            f"Celery 正常：运行容器 {running_count}/{replicas}，"
            f"Worker 节点 {len(workers)} 个，每容器并发 {concurrency}。"
        )

    return {
        "enabled": enabled,
        "fallback_local_enabled": fallback_local,
        "redis_configured": redis_ok,
        "broker_configured": broker_url,
        "broker_reachable": broker_reachable,
        "worker_online": worker_online,
        "workers": workers,
        "worker_concurrency": concurrency,
        "worker_replicas": replicas,
        "worker_process_count": len(workers),
        "running_container_count": running_count,
        "container_count": container_count,
        "deploy_diagnostics": diag,
        "summary": summary,
    }


def resolve_pipeline_dispatch_mode(db: Session) -> tuple[DispatchMode, str | None]:
    """返回执行方式与可选提示日志（写入发布记录）。"""
    if not pipeline_use_celery_enabled(db):
        return "local", None
    if not redis_configured(db) or not _broker_reachable(db):
        if celery_fallback_local_enabled(db):
            return "local", "Celery Broker 不可用，已启用本地回退，改用本地线程执行…"
        return "fail", "Celery Broker 不可用，且未启用本地回退；请检查 Redis/Broker 或开启本地回退。"
    if celery_worker_ready():
        return "celery", None
    if celery_fallback_local_enabled(db):
        return "local", "Celery Worker 未响应，已启用本地回退，改用本地线程执行…"
    return "celery", "Celery Worker 暂未响应，任务已入 Broker 队列等待 Worker（未启用本地回退）…"
