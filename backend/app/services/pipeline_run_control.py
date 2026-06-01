"""发布任务运行控制：取消标记、编译容器命名与清理。"""

from __future__ import annotations

import shutil
import subprocess
import threading
import time
from typing import Any

from app.services.redis_lock import _get_redis, _local_guard

COMPILE_CONTAINER_PREFIX = "ops-compile-"
_CANCEL_KEY = "cancel:pipeline:run:{run_id}"
_CANCEL_TTL = 86400

_active: dict[int, dict[str, Any]] = {}
_active_lock = threading.Lock()
_local_cancelled: set[int] = set()


def compile_container_name(run_id: int) -> str:
    return f"{COMPILE_CONTAINER_PREFIX}{run_id}"


def _cancel_key(run_id: int) -> str:
    return _CANCEL_KEY.format(run_id=run_id)


def mark_run_cancelled(run_id: int) -> None:
    redis = _get_redis()
    if redis:
        redis.setex(_cancel_key(run_id), _CANCEL_TTL, "1")
    with _local_guard:
        _local_cancelled.add(run_id)


def clear_run_cancelled(run_id: int) -> None:
    redis = _get_redis()
    if redis:
        redis.delete(_cancel_key(run_id))
    with _local_guard:
        _local_cancelled.discard(run_id)


def is_run_cancelled(run_id: int) -> bool:
    redis = _get_redis()
    if redis:
        try:
            if redis.exists(_cancel_key(run_id)):
                return True
        except Exception:
            pass
    with _local_guard:
        return run_id in _local_cancelled


def register_run_process(
    run_id: int,
    proc: subprocess.Popen[Any],
    *,
    container_name: str | None = None,
) -> None:
    with _active_lock:
        _active[run_id] = {"proc": proc, "container": container_name}


def unregister_run_process(run_id: int) -> None:
    with _active_lock:
        _active.pop(run_id, None)


def _docker_bin() -> str | None:
    return shutil.which("docker")


def remove_compile_container(run_id: int) -> str | None:
    """强制停止并删除编译容器（docker rm -f）。"""
    docker_bin = _docker_bin()
    if not docker_bin:
        return None
    name = compile_container_name(run_id)
    proc = subprocess.run(
        [docker_bin, "rm", "-f", name],
        capture_output=True,
        text=True,
        timeout=30,
    )
    detail = (proc.stderr or proc.stdout or "").strip()
    if proc.returncode == 0:
        return f"已停止并删除编译容器 {name}"
    if "No such container" in detail or "no such container" in detail.lower():
        return None
    return f"清理编译容器 {name} 失败: {detail or proc.returncode}"


def stop_run_build(run_id: int) -> list[str]:
    """取消任务时调用：标记取消、删除编译容器、终止 Worker 内子进程。"""
    mark_run_cancelled(run_id)
    notes: list[str] = []

    msg = remove_compile_container(run_id)
    if msg:
        notes.append(msg)

    with _active_lock:
        entry = _active.pop(run_id, None)
    if entry:
        proc = entry.get("proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
                proc.wait(timeout=5)
                notes.append("已终止编译子进程")
            except Exception as exc:
                notes.append(f"终止编译子进程失败: {exc}")

    return notes


def start_cancel_watcher(run_id: int, proc: subprocess.Popen[Any]) -> threading.Event:
    """后台检测取消标记，静默阶段（如 npm i）也能及时 kill。"""
    cancelled = threading.Event()

    def _watch() -> None:
        while proc.poll() is None:
            if is_run_cancelled(run_id):
                cancelled.set()
                remove_compile_container(run_id)
                try:
                    proc.kill()
                except OSError:
                    pass
                return
            time.sleep(0.5)

    threading.Thread(target=_watch, daemon=True).start()
    return cancelled
