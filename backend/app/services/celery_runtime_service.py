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

_compose_cli_prefix: list[str] | None = None
_compose_cli_label: str = ""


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


def _docker_socket_path() -> str | None:
    for candidate in (
        os.environ.get("DOCKER_SOCKET_HOST_PATH", "").strip(),
        "/var/run/docker.sock",
        "/run/docker.sock",
    ):
        if candidate and Path(candidate).exists():
            return candidate
    return None


def _docker_available() -> bool:
    return _docker_socket_path() is not None


def _run_cmd(argv: list[str], *, timeout: int = 180, cwd: str | None = None) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            cwd=cwd,
        )
        return proc.returncode, (proc.stdout or "").strip(), (proc.stderr or "").strip()
    except FileNotFoundError:
        return 127, "", f"命令不存在: {argv[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"命令超时: {' '.join(shlex.quote(a) for a in argv)}"


def _compose_project_dir() -> Path | None:
    """Compose 工作目录：须与宿主机项目根目录 bind 挂载到容器内的同一路径。"""
    raw = (os.environ.get("CELERY_DEPLOY_PROJECT_DIR") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    return path if path.is_dir() else None


def _compose_file() -> Path | None:
    raw = (os.environ.get("CELERY_DEPLOY_COMPOSE_FILE") or "").strip()
    if raw:
        path = Path(raw)
        if path.is_file():
            return path
    project = _compose_project_dir()
    if project:
        for name in ("docker-compose.prod.yml", "docker-compose.yml"):
            candidate = project / name
            if candidate.is_file():
                return candidate
    for legacy in (
        Path("/app/deploy/docker-compose.prod.yml"),
        Path("/app/deploy/docker-compose.yml"),
    ):
        if legacy.is_file():
            return legacy
    return None


def _compose_env_file(compose: Path) -> Path | None:
    explicit = (os.environ.get("CELERY_DEPLOY_ENV_FILE") or "").strip()
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    project = _compose_project_dir()
    if project:
        candidate = project / ".env"
        if candidate.is_file():
            return candidate
    for candidate in (
        compose.parent / ".env",
        Path("/app/deploy/.env"),
    ):
        if candidate.is_file():
            return candidate
    return None


def _compose_working_dir(compose: Path) -> str:
    project = _compose_project_dir()
    if project:
        return str(project)
    return str(compose.parent)


def _compose_project_name(compose: Path) -> str:
    explicit = (os.environ.get("CELERY_DEPLOY_COMPOSE_PROJECT") or "").strip()
    if explicit:
        return explicit
    try:
        text = compose.read_text(encoding="utf-8")
        match = re.search(r"^name:\s*['\"]?([^'\"\s]+)", text, re.MULTILINE)
        if match:
            return match.group(1).strip()
    except OSError:
        pass
    project = _compose_project_dir()
    if project:
        return project.name
    return compose.parent.name


def _resolve_compose_cli() -> tuple[list[str], str]:
    """检测 docker compose 插件或 docker-compose 独立命令。"""
    global _compose_cli_prefix, _compose_cli_label
    if _compose_cli_prefix is not None:
        return _compose_cli_prefix, _compose_cli_label

    code, _, _ = _run_cmd(["docker", "compose", "version"], timeout=15)
    if code == 0:
        _compose_cli_prefix = ["docker", "compose"]
        _compose_cli_label = "docker compose (plugin)"
        return _compose_cli_prefix, _compose_cli_label

    for binary in (
        "docker-compose",
        "/usr/local/bin/docker-compose",
        "/usr/libexec/docker/cli-plugins/docker-compose",
    ):
        bcode, _, _ = _run_cmd([binary, "version"], timeout=15)
        if bcode == 0:
            _compose_cli_prefix = [binary]
            _compose_cli_label = binary
            return _compose_cli_prefix, _compose_cli_label

    _compose_cli_prefix = []
    _compose_cli_label = ""
    return _compose_cli_prefix, _compose_cli_label


def _compose_base_argv(compose: Path) -> list[str]:
    prefix, _ = _resolve_compose_cli()
    if not prefix:
        prefix = ["docker", "compose"]
    argv = [*prefix, "-f", str(compose)]
    project = _compose_project_name(compose)
    if project:
        argv.extend(["-p", project])
    env_file = _compose_env_file(compose)
    if env_file:
        argv.extend(["--env-file", str(env_file)])
    return argv


def list_celery_containers() -> list[dict[str, str]]:
    """列出 compose 的 celery 服务容器（运行中优先）。"""
    project = (os.environ.get("CELERY_DEPLOY_COMPOSE_PROJECT") or "").strip()
    containers: list[dict[str, str]] = []
    filters = ["label=com.docker.compose.service=celery"]
    if project:
        filters.append(f"label=com.docker.compose.project={project}")
    for status in ("running", "exited", "created"):
        argv = [
            "docker",
            "ps",
            "-a",
            *filters,
            f"--filter=status={status}",
            "--format",
            "{{.ID}}\t{{.Names}}\t{{.Status}}",
        ]
        code, out, _ = _run_cmd(argv, timeout=15)
        if code != 0 or not out:
            continue
        seen: set[str] = set()
        for line in out.splitlines():
            parts = line.split("\t", 2)
            if len(parts) < 2:
                continue
            cid, name = parts[0].strip(), parts[1].strip()
            if not cid or cid in seen:
                continue
            seen.add(cid)
            status_text = parts[2].strip() if len(parts) > 2 else status
            containers.append({"id": cid, "name": name, "status": status_text})
    if containers:
        return containers

    code, out, _ = _run_cmd(
        ["docker", "ps", "-a", "--filter", "name=celery", "--format", "{{.ID}}\t{{.Names}}\t{{.Status}}"],
        timeout=15,
    )
    if code != 0 or not out:
        return []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) < 2:
            continue
        containers.append({
            "id": parts[0].strip(),
            "name": parts[1].strip(),
            "status": parts[2].strip() if len(parts) > 2 else "",
        })
    return containers


def get_deploy_diagnostics() -> dict[str, Any]:
    compose = _compose_file()
    env_file = _compose_env_file(compose) if compose else None
    containers = list_celery_containers() if _docker_available() else []
    running = [c for c in containers if "up" in c.get("status", "").lower()]
    code, _, err = _run_cmd(["docker", "info"], timeout=10) if _docker_available() else (127, "", "no socket")
    compose_prefix, compose_cli = _resolve_compose_cli()
    compose_ok = False
    compose_err = ""
    if compose and _docker_available() and compose_prefix:
        ccode, _, cerr = _run_cmd([*_compose_base_argv(compose), "version"], timeout=15)
        compose_ok = ccode == 0
        compose_err = cerr
    elif _docker_available() and not compose_prefix:
        compose_err = (
            "未检测到 docker compose 插件或 docker-compose 命令。"
            "请无缓存重建 backend 镜像（Dockerfile 已内置 compose 插件）。"
        )
    project_dir = _compose_project_dir()
    return {
        "docker_socket": _docker_socket_path(),
        "docker_usable": code == 0,
        "docker_error": err if code != 0 else "",
        "compose_cli": compose_cli,
        "compose_cli_available": bool(compose_prefix),
        "compose_project_dir": str(project_dir) if project_dir else "",
        "compose_project_dir_exists": bool(project_dir),
        "compose_file": str(compose) if compose else "",
        "compose_file_exists": bool(compose),
        "compose_env_file": str(env_file) if env_file else "",
        "compose_env_exists": bool(env_file),
        "compose_project": _compose_project_name(compose) if compose else "",
        "compose_cli_ok": compose_ok,
        "compose_cli_error": compose_err,
        "container_count": len(containers),
        "running_container_count": len(running),
        "containers": containers[:20],
    }


def public_deploy_diagnostics(diag: dict[str, Any]) -> dict[str, Any]:
    """面向 API/界面的部署诊断：不暴露容器列表、compose 路径等基础设施细节。"""
    if not diag:
        return {}
    out = dict(diag)
    for key in (
        "containers",
        "compose_project_dir",
        "compose_file",
        "compose_env_file",
        "docker_socket",
        "compose_project",
    ):
        out.pop(key, None)
    return out


def apply_celery_deployment(db: Session) -> dict[str, Any]:
    """按界面配置扩容/重启 Celery 容器。"""
    concurrency = get_celery_worker_concurrency(db)
    replicas = get_celery_worker_replicas(db)
    messages: list[str] = []
    scale_ok = False

    if not _docker_available():
        return {
            "ok": False,
            "concurrency": concurrency,
            "replicas": replicas,
            "restarted": 0,
            "worker_containers": 0,
            "running_containers": 0,
            "message": (
                f"已保存：并发数 {concurrency}、副本数 {replicas}。"
                "backend 容器内未找到 docker.sock，请确认 compose 已挂载 "
                "/var/run/docker.sock 到 backend，并重建 backend 镜像（含 docker CLI）。"
            ),
            "diagnostics": public_deploy_diagnostics(get_deploy_diagnostics()),
        }

    code, _, derr = _run_cmd(["docker", "info"], timeout=15)
    if code != 0:
        return {
            "ok": False,
            "concurrency": concurrency,
            "replicas": replicas,
            "restarted": 0,
            "worker_containers": 0,
            "running_containers": 0,
            "message": f"backend 无法访问 Docker（docker info 失败）: {derr or code}。请确认 app 用户在 docker 组内。",
            "diagnostics": public_deploy_diagnostics(get_deploy_diagnostics()),
        }

    compose_prefix, compose_cli = _resolve_compose_cli()
    if not compose_prefix:
        return {
            "ok": False,
            "concurrency": concurrency,
            "replicas": replicas,
            "restarted": 0,
            "worker_containers": 0,
            "running_containers": 0,
            "message": (
                f"已保存：并发数 {concurrency}、副本数 {replicas}。"
                "backend 容器内仅有 docker 命令、无 compose（会出现 unknown shorthand flag: 'f'）。"
                "请在宿主机 /app/spug 执行: docker compose build --no-cache backend && docker compose up -d backend"
            ),
            "diagnostics": public_deploy_diagnostics(get_deploy_diagnostics()),
        }

    compose = _compose_file()
    if not compose:
        messages.append(
            "未配置 CELERY_DEPLOY_COMPOSE_FILE 或 compose 文件未挂载到 backend，"
            "无法自动 scale；仅尝试按名称重启 celery 容器。"
        )
    else:
        env_file = _compose_env_file(compose)
        if not env_file:
            messages.append(
                "未找到 deploy/.env，Compose 扩容可能失败。"
                "请设置 CELERY_DEPLOY_HOST_DIR 挂载整个项目目录，或挂载 ./.env 到 CELERY_DEPLOY_ENV_FILE。"
            )
        if not _compose_project_dir():
            messages.append(
                "未设置 CELERY_DEPLOY_PROJECT_DIR（须与宿主机项目根 bind 到容器内同路径，"
                "例如宿主机 /opt/opsplatform → 容器 /opt/opsplatform）。"
                "否则 compose 相对路径会解析成宿主机不存在的 /app/deploy/…"
            )
        argv = [
            *_compose_base_argv(compose),
            "up",
            "-d",
            "--no-deps",
            "--remove-orphans",
            "--scale",
            f"celery={replicas}",
            "celery",
        ]
        scode, sout, serr = _run_cmd(argv, timeout=300, cwd=_compose_working_dir(compose))
        detail = (serr or sout or "").strip()
        if scode == 0:
            scale_ok = True
            messages.append(
                f"Compose ({compose_cli}) 已将 celery 服务调整为 {replicas} 个容器"
            )
        else:
            hint = ""
            if "unknown shorthand flag: 'f'" in detail:
                hint = "（容器内无 compose 插件，请无缓存重建 backend 镜像）"
            messages.append(f"Compose 扩容失败 (exit {scode}){hint}: {detail[:500]}")

    containers = list_celery_containers()
    restarted = 0
    for item in containers:
        cid = item.get("id") or ""
        if not cid:
            continue
        rcode, _, rerr = _run_cmd(["docker", "restart", cid], timeout=90)
        if rcode == 0:
            restarted += 1
        else:
            messages.append(f"重启 {item.get('name', cid[:12])} 失败: {rerr}")

    running = [c for c in list_celery_containers() if "up" in c.get("status", "").lower()]

    if scale_ok and len(running) >= replicas:
        messages.append(
            f"当前运行中 Celery 容器 {len(running)} 个，每容器并发 {concurrency}"
        )
    elif scale_ok and len(running) < replicas:
        messages.append(
            f"Compose 已执行但仅 {len(running)}/{replicas} 个容器在运行，请 docker compose ps 查看日志"
        )
    elif restarted:
        messages.append(
            f"已重启 {restarted} 个容器；运行中 {len(running)} 个，目标副本 {replicas}，并发 {concurrency}"
        )

    diag = get_deploy_diagnostics()
    ok = scale_ok and len(running) >= replicas or (scale_ok and restarted > 0) or (
        not compose and restarted > 0 and len(running) > 0
    )

    return {
        "ok": ok,
        "concurrency": concurrency,
        "replicas": replicas,
        "restarted": restarted,
        "worker_containers": len(containers),
        "running_containers": len(running),
        "message": " ".join(messages) if messages else "未执行任何操作",
        "diagnostics": public_deploy_diagnostics(diag),
    }


def auto_apply_celery_on_startup(db: Session) -> dict[str, Any] | None:
    """backend 启动后按界面持久化配置自动 scale/restart Celery（compose 重启后恢复副本与并发）。"""
    import logging

    logger = logging.getLogger(__name__)
    flag = os.environ.get("CELERY_AUTO_APPLY_ON_START", "true").strip().lower()
    if flag in ("0", "false", "no", "off"):
        logger.info("CELERY_AUTO_APPLY_ON_START=disabled，跳过 Celery 自动应用")
        return None
    if not bool(get_cached("pipeline_use_celery", db)):
        return None
    if not _docker_available():
        logger.info("未检测到 docker.sock，跳过 Celery 自动应用")
        return None
    try:
        result = apply_celery_deployment(db)
        logger.info("Celery 自动应用: %s", result.get("message"))
        return result
    except Exception:
        logger.exception("Celery 自动应用失败")
        return None
