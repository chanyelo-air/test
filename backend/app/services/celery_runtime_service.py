"""Celery Worker 并发/副本配置与应用（Docker 环境）。"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.services.system_settings_service import get_cached

_CONCURRENCY_MIN = 1
_CONCURRENCY_MAX = 32
_REPLICAS_MIN = 1
_REPLICAS_MAX = 8


def get_celery_worker_concurrency(db: Session | None = None) -> int:
    if db is not None:
        raw = get_cached("celery_worker_concurrency", db)
    else:
        from app.core.database import SessionLocal

        db = SessionLocal()
        try:
            raw = get_cached("celery_worker_concurrency", db)
        finally:
            db.close()
    try:
        value = int(raw or 2)
    except (TypeError, ValueError):
        value = 2
    return max(_CONCURRENCY_MIN, min(_CONCURRENCY_MAX, value))


def get_celery_worker_replicas(db: Session | None = None) -> int:
    if db is not None:
        raw = get_cached("celery_worker_replicas", db)
    else:
        from app.core.database import SessionLocal

        db = SessionLocal()
        try:
            raw = get_cached("celery_worker_replicas", db)
        finally:
            db.close()
    try:
        value = int(raw or 1)
    except (TypeError, ValueError):
        value = 1
    return max(_REPLICAS_MIN, min(_REPLICAS_MAX, value))


def _docker_available() -> bool:
    sock = os.environ.get("DOCKER_SOCKET_HOST_PATH", "/var/run/docker.sock")
    if Path(sock).exists():
        return True
    return Path("/var/run/docker.sock").exists() or Path("/run/docker.sock").exists()


def _run_cmd(argv: list[str], *, timeout: int = 120) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except FileNotFoundError:
        return 127, "", f"命令不存在: {argv[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"命令超时: {' '.join(shlex.quote(a) for a in argv)}"


def _list_celery_container_ids() -> list[str]:
    code, out, _ = _run_cmd(
        ["docker", "ps", "-a", "--filter", "name=celery", "--format", "{{.ID}}"],
        timeout=15,
    )
    if code != 0 or not out:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def _compose_file() -> Path | None:
    raw = (os.environ.get("CELERY_DEPLOY_COMPOSE_FILE") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_file() else None


def apply_celery_deployment(db: Session) -> dict[str, Any]:
    """按界面配置尝试扩容/重启 Celery 容器（需 backend 挂载 docker.sock）。"""
    concurrency = get_celery_worker_concurrency(db)
    replicas = get_celery_worker_replicas(db)
    messages: list[str] = []

    if not _docker_available():
        return {
            "ok": False,
            "concurrency": concurrency,
            "replicas": replicas,
            "restarted": 0,
            "message": (
                f"已保存：并发数 {concurrency}、副本数 {replicas}。"
                "当前环境未挂载 Docker 套接字，请手动执行："
                f" docker compose up -d --scale celery={replicas} && docker compose restart celery"
            ),
        }

    compose = _compose_file()
    if compose and replicas > 1:
        project = (os.environ.get("CELERY_DEPLOY_COMPOSE_PROJECT") or "").strip()
        argv = ["docker", "compose", "-f", str(compose)]
        if project:
            argv.extend(["-p", project])
        argv.extend(["up", "-d", "--scale", f"celery={replicas}", "celery"])
        code, out, err = _run_cmd(argv, timeout=180)
        if code == 0:
            messages.append(f"已通过 Compose 将 celery 扩容为 {replicas} 个容器")
        else:
            detail = err or out or f"exit {code}"
            messages.append(f"Compose 扩容失败: {detail}")

    container_ids = _list_celery_container_ids()
    restarted = 0
    for cid in container_ids:
        code, _, err = _run_cmd(["docker", "restart", cid], timeout=60)
        if code == 0:
            restarted += 1
        else:
            messages.append(f"重启容器 {cid[:12]} 失败: {err}")

    if restarted:
        messages.append(
            f"已重启 {restarted} 个 Celery 容器，启动时将读取并发数 {concurrency}（每容器 --concurrency）"
        )
    elif not messages:
        messages.append(
            f"未找到名称含 celery 的容器。请确认 compose 服务名称为 celery，或手动重启；目标并发数 {concurrency}"
        )

    ok = restarted > 0 or any("扩容" in m for m in messages)
    return {
        "ok": ok,
        "concurrency": concurrency,
        "replicas": replicas,
        "restarted": restarted,
        "worker_containers": len(container_ids),
        "message": " ".join(messages),
    }
