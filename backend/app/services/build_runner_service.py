"""本机构建：运行时安装、Git 同步、编译脚本执行。"""

from __future__ import annotations

import base64
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from app.services.pipeline_run_control import (
    compile_container_name,
    is_run_cancelled,
    register_run_process,
    remove_compile_container,
    start_cancel_watcher,
    unregister_run_process,
)

from app.core.config import settings
from app.core.shell_safety import (
    assert_docker_image_ref,
    build_docker_rm_command,
    build_docker_run_command,
    split_docker_extra_args,
)

_SCRIPT_SECRET_ENV_KEYS = frozenset({
    "REGISTRY_PASSWORD",
    "registry_password",
    "REGISTRY_USERNAME",
    "registry_username",
})
_SUBPROCESS_UTF8 = {"encoding": "utf-8", "errors": "replace"}


def _strip_secret_env_keys(env: dict[str, str]) -> dict[str, str]:
    """从传入脚本子进程的环境变量中移除仓库凭据（登录由平台侧完成）。"""
    return {k: v for k, v in env.items() if k not in _SCRIPT_SECRET_ENV_KEYS}


def _env_for_shell_export(env: dict[str, str]) -> dict[str, str]:
    return _strip_secret_env_keys(env)


def _build_subprocess_env(overlay: dict[str, str] | None = None) -> dict[str, str]:
    merged = os.environ.copy()
    if overlay:
        merged.update(_strip_secret_env_keys(overlay))
    return merged


def _registry_credentials(env: dict[str, str]) -> tuple[str, str, str] | None:
    host = (env.get("REGISTRY_HOST") or "").strip()
    user = (env.get("REGISTRY_USERNAME") or "").strip()
    password = (env.get("REGISTRY_PASSWORD") or "").strip()
    if not host or not user or not password:
        return None
    return host, user, password


def _write_docker_registry_config(cwd: Path, env: dict[str, str]) -> Path | None:
    """写入 workspace 内 Docker 认证（编译容器经 docker.sock push 时读取 DOCKER_CONFIG）。"""
    creds = _registry_credentials(env)
    if not creds:
        return None
    host, user, password = creds
    cfg_dir = cwd / ".ops-registry"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "config.json"
    auth = base64.b64encode(f"{user}:{password}".encode()).decode()
    auths: dict[str, dict[str, str]] = {host: {"auth": auth}}
    if not host.startswith("http"):
        auths[f"https://{host}"] = {"auth": auth}
        auths[f"http://{host}"] = {"auth": auth}
    cfg_path.write_text(json.dumps({"auths": auths}), encoding="utf-8")
    cfg_path.chmod(0o600)
    return cfg_dir


def _docker_registry_login(
    env: dict[str, str],
    *,
    docker_bin: str,
    on_line: Callable[[str], None] | None = None,
    label: str = "",
) -> tuple[int, str, str]:
    """Worker 侧 docker login（密码不经 shell 脚本，避免 -x 泄露）。"""
    creds = _registry_credentials(env)
    if not creds:
        msg = "脚本含 docker pull/push/login，但任务环境未绑定镜像仓库或缺少用户名/密码"
        if on_line:
            on_line(f"ERROR: {msg}")
        return 1, "", msg + "\n"
    host, user, password = creds
    proc = subprocess.run(
        [docker_bin, "login", f"--username={user}", "--password-stdin", host],
        input=password,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        **_SUBPROCESS_UTF8,
    )
    detail = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        msg = detail or "docker login 失败"
        if on_line:
            on_line(f"ERROR: {msg}")
        return proc.returncode, detail, msg + "\n"
    return 0, "", ""


def _script_needs_registry_login(script: str) -> bool:
    return bool(re.search(r"\bdocker\s+(pull|push|login)\b", script, re.IGNORECASE))


def _strip_script_docker_login(script: str) -> str:
    """移除脚本中的 docker login（由平台在 Worker/远程主机侧完成，避免非 TTY 交互登录）。"""
    kept: list[str] = []
    for line in script.splitlines():
        if re.search(r"\bdocker\s+login\b", line, re.IGNORECASE):
            continue
        if re.search(r"\|\s*docker\s+login\b", line, re.IGNORECASE):
            continue
        kept.append(line)
    body = "\n".join(kept).strip()
    return f"{body}\n" if body else ""


RUNTIME_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "runtimes"
BUILD_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "builds"
CONTAINER_DATA_ROOT = Path(__file__).resolve().parent.parent.parent / "data"

# Git / bash 等通常为 UTF-8；中文 Windows 上 PowerShell 控制台输出为 GBK(cp936)
def _subprocess_console_text() -> dict[str, str]:
    if _is_windows():
        import locale

        enc = locale.getpreferredencoding(False) or "gbk"
        return {"encoding": enc, "errors": "replace"}
    return dict(_SUBPROCESS_UTF8)

LANGUAGE_VERSIONS: dict[str, list[str]] = {
    "none": [],
    "go": ["1.21", "1.22", "1.23"],
    "node": ["18", "20", "22"],
    "python": ["3.10", "3.11", "3.12"],
    "java": ["11", "17", "21"],
}


def detect_platform() -> dict[str, str]:
    system = platform.system().lower()
    machine = platform.machine().lower()
    if system == "windows":
        os_name = "windows"
    elif system == "darwin":
        os_name = "macos"
    else:
        os_name = "linux"
    return {"os": os_name, "arch": machine, "system": system}


def _is_windows() -> bool:
    return platform.system().lower() == "windows"


def _find_bash_executable() -> str | None:
    env_path = (os.environ.get("BASH_PATH") or os.environ.get("GIT_BASH") or "").strip()
    candidates = [
        env_path,
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
        r"C:\Program Files (x86)\Git\bin\bash.exe",
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    return shutil.which("bash")


def _run_argv(
    argv: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 3600,
) -> tuple[int, str, str]:
    merged = _build_subprocess_env(env)
    proc = subprocess.run(
        argv,
        shell=False,
        cwd=str(cwd) if cwd else None,
        env=merged,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        **_SUBPROCESS_UTF8,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _run(cmd: str, *, cwd: Path | None = None, env: dict[str, str] | None = None, timeout: int = 3600):
    merged = _build_subprocess_env(env)
    proc = subprocess.run(
        cmd,
        shell=True,
        cwd=str(cwd) if cwd else None,
        env=merged,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        **_SUBPROCESS_UTF8,
    )
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def _run_stream(
    cmd: str,
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 3600,
    on_line: Callable[[str], None] | None = None,
) -> tuple[int, str, str]:
    merged = _build_subprocess_env(env)
    proc = subprocess.Popen(
        cmd,
        shell=True,
        cwd=str(cwd) if cwd else None,
        env=merged,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        **_SUBPROCESS_UTF8,
    )
    lines: list[str] = []
    try:
        if proc.stdout:
            for line in proc.stdout:
                lines.append(line)
                if on_line and line.rstrip("\r\n"):
                    on_line(line.rstrip("\r\n"))
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        msg = f"命令超时 ({timeout}s): {cmd}\n"
        lines.append(msg)
        if on_line:
            on_line(msg.rstrip())
        return 124, "".join(lines), msg
    return proc.returncode or 0, "".join(lines), ""


def _run_argv_stream(
    argv: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    timeout: int = 3600,
    on_line: Callable[[str], None] | None = None,
    log_cmd: str | None = None,
    text_kwargs: dict[str, str] | None = None,
    run_id: int | None = None,
) -> tuple[int, str, str]:
    merged = _build_subprocess_env(env)
    if on_line and log_cmd:
        on_line(log_cmd)
    proc = subprocess.Popen(
        argv,
        cwd=str(cwd) if cwd else None,
        env=merged,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        **(text_kwargs or _SUBPROCESS_UTF8),
    )
    cancelled = start_cancel_watcher(run_id, proc) if run_id is not None else None
    if run_id is not None:
        register_run_process(run_id, proc)
    lines: list[str] = []
    try:
        if proc.stdout:
            for line in proc.stdout:
                if run_id is not None and is_run_cancelled(run_id):
                    proc.kill()
                    msg = "任务已取消\n"
                    lines.append(msg)
                    if on_line:
                        on_line(msg.rstrip())
                    return 130, "".join(lines), msg
                lines.append(line)
                if on_line and line.rstrip("\r\n"):
                    on_line(line.rstrip("\r\n"))
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        msg = f"命令超时 ({timeout}s): {' '.join(argv)}\n"
        lines.append(msg)
        if on_line:
            on_line(msg.rstrip())
        return 124, "".join(lines), msg
    finally:
        if run_id is not None:
            unregister_run_process(run_id)
    if cancelled and cancelled.is_set():
        msg = "任务已取消\n"
        if on_line:
            on_line(msg.rstrip())
        return 130, "".join(lines), msg
    return proc.returncode or 0, "".join(lines), ""


def _run_docker_script_stream(
    argv: list[str],
    script_text: str,
    *,
    timeout: int = 3600,
    on_line: Callable[[str], None] | None = None,
    run_id: int | None = None,
    container_name: str | None = None,
) -> tuple[int, str, str]:
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        **_SUBPROCESS_UTF8,
    )
    cancelled = start_cancel_watcher(run_id, proc) if run_id is not None else None
    if run_id is not None:
        register_run_process(run_id, proc, container_name=container_name)
    lines: list[str] = []
    assert proc.stdin is not None
    proc.stdin.write(script_text)
    proc.stdin.close()
    try:
        if proc.stdout:
            for line in proc.stdout:
                if run_id is not None and is_run_cancelled(run_id):
                    proc.kill()
                    msg = "任务已取消\n"
                    lines.append(msg)
                    if on_line:
                        on_line(msg.rstrip())
                    return 130, "".join(lines), msg
                lines.append(line)
                if on_line and line.rstrip("\r\n"):
                    on_line(line.rstrip("\r\n"))
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        msg = f"命令超时 ({timeout}s): {' '.join(argv)}\n"
        lines.append(msg)
        if on_line:
            on_line(msg.rstrip())
        return 124, "".join(lines), msg
    finally:
        if run_id is not None:
            unregister_run_process(run_id)
    if cancelled and cancelled.is_set():
        msg = "任务已取消\n"
        if on_line:
            on_line(msg.rstrip())
        return 130, "".join(lines), msg
    return proc.returncode or 0, "".join(lines), ""


def _run_git(
    args: list[str],
    *,
    cwd: Path | None = None,
    timeout: int = 600,
    on_line: Callable[[str], None] | None = None,
    log_cmd: str | None = None,
) -> tuple[int, str, str]:
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("PYTHONIOENCODING", "utf-8")
    if on_line:
        on_line(
            log_cmd
            or f"+ git -c credential.helper= {' '.join(shlex.quote(str(a)) for a in args)}"
        )
    proc = subprocess.Popen(
        ["git", "-c", "credential.helper=", *args],
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=env,
        **_SUBPROCESS_UTF8,
    )
    lines: list[str] = []
    try:
        if proc.stdout:
            for line in proc.stdout:
                lines.append(line)
                if on_line and line.rstrip("\r\n"):
                    on_line(line.rstrip("\r\n"))
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        msg = "git 命令超时\n"
        lines.append(msg)
        if on_line:
            on_line(msg.rstrip())
        return 124, "".join(lines), msg
    return proc.returncode or 0, "".join(lines), ""


def render_script(template: str, mapping: dict[str, str]) -> str:
    from app.core.shell_safety import render_script_safe

    return render_script_safe(template, mapping)


def build_script_context(
    *,
    build_id: str,
    build_number: str = "",
    project_code: str = "",
    app_name: str,
    env_name: str,
    ref: str,
    ref_type: str,
    workdir: str,
    repo_url: str,
    publish_target: str,
    remote_hosts: str = "",
    build_container_image: str = "",
) -> dict[str, str]:
    git_tag = ref if ref_type == "tag" else ""
    branch = ref if ref_type == "branch" else ""
    # {tag} / $TAG：Git Tag 优先，否则用 ref（分支名或版本号）；$GIT_TAG 仅 Git Tag（分支发布时为空）
    tag_or_ref = git_tag or ref
    image_tag = f"{tag_or_ref}.{build_id}" if tag_or_ref and build_id else tag_or_ref or build_id
    return {
        "{build_id}": build_id,
        "{build_number}": build_number or build_id,
        "{ref}": ref,
        "{git_tag}": git_tag,
        "{tag}": tag_or_ref,
        "{branch}": branch,
        "{image_tag}": image_tag,
        "{project_code}": project_code,
        "{app_name}": app_name,
        "{env_name}": env_name,
        "{workdir}": workdir,
        "{repo_url}": repo_url,
        "{publish_target}": publish_target,
        "{remote_hosts}": remote_hosts,
        "{build_container_image}": build_container_image,
    }


def script_env(context: dict[str, str]) -> dict[str, str]:
    ref = context.get("{ref}", "")
    git_tag = context.get("{git_tag}", "")
    tag = context.get("{tag}", "") or ref
    build_id = context.get("{build_id}", "")
    image_tag = context.get("{image_tag}", "") or (f"{tag}.{build_id}" if tag and build_id else tag or build_id)
    return {
        "BUILD_ID": build_id,
        "BUILD_NUMBER": context.get("{build_number}", build_id),
        "DEPLOY_REF": ref,
        "DEPLOY_TAG": context.get("{tag}", "") or ref,
        "GIT_TAG": git_tag,
        "DEPLOY_BRANCH": context.get("{branch}", ""),
        "APP_NAME": context.get("{app_name}", ""),
        "PROJECT_CODE": context.get("{project_code}", ""),
        "ENV_NAME": context.get("{env_name}", ""),
        "GIT_WORKDIR": context.get("{workdir}", ""),
        "WORKSPACE": context.get("{workdir}", ""),
        "GIT_REPO_URL": context.get("{repo_url}", ""),
        "PUBLISH_TARGET": context.get("{publish_target}", ""),
        "REMOTE_HOSTS": context.get("{remote_hosts}", ""),
        "BUILD_CONTAINER_IMAGE": context.get("{build_container_image}", ""),
        "IMAGE_TAG": image_tag,
        "TAG": tag,
        "REF": ref,
        "VERSION": ref,
        # Jenkins / PowerShell 兼容（$env:tag、$env:build_id）
        "git_tag": git_tag,
        "tag": tag,
        "build_id": build_id,
        "ref": ref,
        "image_tag": image_tag,
        "version": ref,
    }


def ensure_runtime(language: str, version: str, auto_install: bool) -> tuple[dict[str, str], list[str]]:
    logs: list[str] = []
    lang = (language or "none").strip().lower()
    if lang in ("", "none", "custom"):
        return {}, logs

    plat = detect_platform()
    logs.append(f"检测到运行环境: {plat['os']} / {plat['arch']}")

    env_patch: dict[str, str] = {}
    runtime_dir = RUNTIME_ROOT / lang / ver if (ver := (version or "").strip()) else RUNTIME_ROOT / lang / "default"
    runtime_dir.mkdir(parents=True, exist_ok=True)

    if lang == "go":
        go_bin = runtime_dir / "go" / "bin" / ("go.exe" if _is_windows() else "go")
        if not go_bin.exists() and auto_install:
            logs.append(f"安装 Go {ver} …")
            code, out, err = _install_go(ver, runtime_dir, plat)
            logs.append(out + err)
            if code != 0:
                raise RuntimeError(f"Go {ver} 安装失败")
        if go_bin.exists():
            goroot = runtime_dir / "go"
            env_patch["GOROOT"] = str(goroot)
            env_patch["PATH"] = f"{goroot / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"
        else:
            code, out, err = _run_argv(["go", "version"])
            logs.append(out + err)
            if code != 0:
                raise RuntimeError("未找到 Go，请启用自动安装或手动安装")

    elif lang == "node":
        node_bin = runtime_dir / "bin" / ("node.exe" if _is_windows() else "node")
        if not node_bin.exists() and auto_install:
            logs.append(f"安装 Node.js {ver} …")
            code, out, err = _install_node(ver, runtime_dir, plat)
            logs.append(out + err)
            if code != 0:
                raise RuntimeError(f"Node.js {ver} 安装失败")
        if node_bin.exists():
            env_patch["PATH"] = f"{runtime_dir / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"
        else:
            code, out, err = _run_argv(["node", "-v"])
            logs.append(out + err)
            if code != 0:
                raise RuntimeError("未找到 Node.js，请启用自动安装或手动安装")

    elif lang == "python":
        py_bin = runtime_dir / ("Scripts" if _is_windows() else "bin") / ("python.exe" if _is_windows() else "python3")
        if not py_bin.exists() and auto_install:
            logs.append(f"安装 Python {ver} …")
            code, out, err = _install_python(ver, runtime_dir, plat)
            logs.append(out + err)
            if code != 0:
                raise RuntimeError(f"Python {ver} 安装失败")
        if py_bin.exists():
            env_patch["PATH"] = f"{py_bin.parent}{os.pathsep}{os.environ.get('PATH', '')}"

    elif lang == "java":
        if auto_install and plat["os"] == "linux":
            logs.append(f"尝试安装 OpenJDK {ver} …")
            code, out, err = _run(
                f"sudo apt-get update && sudo apt-get install -y openjdk-{ver}-jdk", timeout=900
            )
            logs.append(out + err)
        code, out, err = _run_argv(["java", "-version"])
        logs.append(out + err)
        if code != 0:
            raise RuntimeError("未找到 Java，请启用自动安装或手动安装")

    return env_patch, logs


def _install_go(version: str, dest: Path, plat: dict[str, str]) -> tuple[int, str, str]:
    if plat["os"] == "linux":
        arch = "amd64" if plat["arch"] in ("x86_64", "amd64") else "arm64"
        url = f"https://go.dev/dl/go{version}.linux-{arch}.tar.gz"
        tmp = dest / "go.tgz"
        code, out, err = _run_argv(["curl", "-fsSL", url, "-o", str(tmp)])
        if code != 0:
            return code, out, err
        return _run_argv(["tar", "-C", str(dest), "-xzf", str(tmp)])
    if plat["os"] == "windows":
        arch = "amd64" if plat["arch"] in ("x86_64", "amd64", "amd64") else "arm64"
        url = f"https://go.dev/dl/go{version}.windows-{arch}.zip"
        tmp = dest / "go.zip"
        code, out, err = _run_argv(["curl", "-fsSL", url, "-o", str(tmp)])
        if code != 0:
            return code, out, err
        return _run(f"powershell -NoProfile -Command \"Expand-Archive -Force '{tmp}' '{dest}'\"")
    return 1, "", f"当前平台 {plat['os']} 暂不支持自动安装 Go，请手动安装\n"


def _install_node(version: str, dest: Path, plat: dict[str, str]) -> tuple[int, str, str]:
    if plat["os"] == "linux":
        arch = "x64" if plat["arch"] in ("x86_64", "amd64") else "arm64"
        url = f"https://nodejs.org/dist/v{version}.0/node-v{version}.0-linux-{arch}.tar.xz"
        tmp = dest / "node.txz"
        code, out, err = _run_argv(["curl", "-fsSL", url, "-o", str(tmp)])
        if code != 0:
            return code, out, err
        dest.mkdir(parents=True, exist_ok=True)
        return _run_argv(["tar", "-xJf", str(tmp), "-C", str(dest), "--strip-components=1"])
    if plat["os"] == "windows":
        arch = "x64" if plat["arch"] in ("x86_64", "amd64") else "arm64"
        url = f"https://nodejs.org/dist/v{version}.0/node-v{version}.0-win-{arch}.zip"
        tmp = dest / "node.zip"
        code, out, err = _run_argv(["curl", "-fsSL", url, "-o", str(tmp)])
        if code != 0:
            return code, out, err
        dest.mkdir(parents=True, exist_ok=True)
        return _run(f"powershell -NoProfile -Command \"Expand-Archive -Force '{tmp}' '{dest}'\"")
    return 1, "", f"当前平台 {plat['os']} 暂不支持自动安装 Node.js，请手动安装\n"


def _install_python(version: str, dest: Path, plat: dict[str, str]) -> tuple[int, str, str]:
    if plat["os"] == "linux":
        return _run(f"python{version} -m venv {shlex.quote(str(dest))} || python3 -m venv {shlex.quote(str(dest))}")
    if plat["os"] == "windows":
        return _run(f"py -{version} -m venv {shlex.quote(str(dest))} || python -m venv {shlex.quote(str(dest))}")
    return 1, "", f"当前平台 {plat['os']} 暂不支持自动安装 Python，请手动安装\n"


def _git_fetch_for_ref(
    workdir: Path,
    ref: str,
    ref_type: str,
    *,
    on_line: Callable[[str], None] | None = None,
) -> tuple[int, str, str]:
    """拉取目标 ref；不 fetch --all --tags，避免无关 tag 冲突（would clobber existing tag）。"""
    code, out, err = _run_git(
        ["-C", str(workdir), "fetch", "origin", "--prune"],
        on_line=on_line,
    )
    combined = out + err
    if code != 0:
        return code, combined, combined.strip() or "git fetch --prune 失败"

    if ref_type == "tag":
        fetch_args = [
            "-C",
            str(workdir),
            "fetch",
            "origin",
            f"refs/tags/{ref}:refs/tags/{ref}",
            "--force",
        ]
        code, out, err = _run_git(fetch_args, on_line=on_line)
        combined += out + err
        if code != 0:
            code, out, err = _run_git(
                ["-C", str(workdir), "fetch", "origin", "tag", ref, "--force"],
                on_line=on_line,
            )
            combined += out + err
    else:
        code, out, err = _run_git(
            ["-C", str(workdir), "fetch", "origin", ref],
            on_line=on_line,
        )
        combined += out + err

    if code != 0:
        return code, combined, combined.strip() or f"git fetch {ref} 失败"
    return 0, combined, ""


def git_sync_local(
    repo_url: str,
    workdir: Path,
    ref: str,
    ref_type: str,
    *,
    on_line: Callable[[str], None] | None = None,
    log_repo_url: str | None = None,
) -> tuple[int, str, str]:
    workdir.parent.mkdir(parents=True, exist_ok=True)
    logs: list[str] = []
    display_url = log_repo_url or repo_url

    if (workdir / ".git").exists():
        code, out, err = _run_git(
            ["-C", str(workdir), "remote", "set-url", "origin", repo_url],
            on_line=on_line,
            log_cmd=f"+ git -C {shlex.quote(str(workdir))} remote set-url origin {shlex.quote(display_url)}",
        )
        if code != 0:
            detail = (out + err).strip() or "git remote set-url 失败"
            return code, out + err, detail
        logs.append(out + err)
        code, out, err = _git_fetch_for_ref(workdir, ref, ref_type, on_line=on_line)
        if code != 0:
            return code, "".join(logs) + out, err
        logs.append(out)
    else:
        clone_cmd = f"+ git clone {shlex.quote(display_url)} {shlex.quote(str(workdir))}"
        code, out, err = _run_git(
            ["clone", repo_url, str(workdir)],
            on_line=on_line,
            log_cmd=clone_cmd,
        )
        if code != 0:
            detail = (out + err).strip() or "git clone 失败"
            return code, out + err, detail
        logs.append(out + err)
        code, out, err = _git_fetch_for_ref(workdir, ref, ref_type, on_line=on_line)
        if code != 0:
            return code, "".join(logs) + out, err
        logs.append(out)

    if ref_type == "tag":
        code, out, err = _run_git(["-C", str(workdir), "checkout", "-f", f"refs/tags/{ref}"], on_line=on_line)
        if code != 0:
            code, out2, err2 = _run_git(["-C", str(workdir), "checkout", "-f", ref], on_line=on_line)
            logs.append(out + err + out2 + err2)
            if code != 0:
                return code, "".join(logs), err2
        else:
            logs.append(out + err)
    else:
        code, out, err = _run_git(["-C", str(workdir), "checkout", "-f", ref], on_line=on_line)
        logs.append(out + err)
        if code != 0:
            return code, "".join(logs), err
        code, out, err = _run_git(["-C", str(workdir), "pull", "--ff-only", "origin", ref], on_line=on_line)
        logs.append(out + err)

    code, out, err = _run_git(["-C", str(workdir), "rev-parse", "HEAD"], on_line=on_line)
    logs.append(out + err)
    if code != 0:
        return code, "".join(logs), err
    return 0, "".join(logs), ""


def git_head_sha(workdir: Path) -> str | None:
    code, out, err = _run_git(["-C", str(workdir), "rev-parse", "HEAD"])
    if code != 0:
        return None
    sha = (out or err).strip().splitlines()[-1] if (out or err).strip() else ""
    return sha[:64] if sha else None


def _looks_like_powershell(script: str) -> bool:
    if re.search(r"\$env:", script):
        return True
    if re.search(r"\bRemove-Item\b", script):
        return True
    if re.search(r"^\s*\$\w+\s*=", script, re.MULTILINE):
        return True
    return False


def _find_powershell_executable() -> str | None:
    for name in ("pwsh", "powershell", "powershell.exe"):
        path = shutil.which(name)
        if path:
            return path
    default = Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    if default.is_file():
        return str(default)
    return None


def _powershell_env_preamble(env: dict[str, str]) -> str:
    lines: list[str] = []
    for key, val in _env_for_shell_export(env).items():
        escaped = str(val).replace("'", "''")
        lines.append(f"$env:{key} = '{escaped}'")
    return "\n".join(lines) + ("\n" if lines else "")


def run_powershell_script(
    script: str,
    *,
    cwd: Path,
    env: dict[str, str],
    on_line: Callable[[str], None] | None = None,
    workspace_label: str | None = None,
    run_id: int | None = None,
) -> tuple[int, str, str]:
    label = workspace_label or cwd.name
    script = script.replace("\r\n", "\n").replace("\r", "\n")
    ps = _find_powershell_executable()
    if not ps:
        msg = "本机未找到 PowerShell（powershell.exe / pwsh）"
        if on_line:
            on_line(f"ERROR: {msg}")
        return 127, "", msg + "\n"

    script_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".ps1",
            delete=False,
            encoding="utf-8-sig",
            newline="\n",
        ) as tmp:
            tmp.write("$ErrorActionPreference = 'Stop'\n")
            tmp.write("$ProgressPreference = 'SilentlyContinue'\n")
            tmp.write(_powershell_env_preamble(env))
            tmp.write(script)
            if not script.endswith("\n"):
                tmp.write("\n")
            script_path = tmp.name

        argv = [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script_path]
        return _run_argv_stream(
            argv,
            cwd=cwd,
            env=env,
            on_line=on_line,
            text_kwargs=_subprocess_console_text(),
            run_id=run_id,
        )
    finally:
        if script_path:
            try:
                os.unlink(script_path)
            except OSError:
                pass


def run_shell_script(
    script: str,
    *,
    cwd: Path,
    env: dict[str, str],
    on_line: Callable[[str], None] | None = None,
    workspace_label: str | None = None,
    run_id: int | None = None,
) -> tuple[int, str, str]:
    label = workspace_label or cwd.name
    script = script.replace("\r\n", "\n").replace("\r", "\n")
    bash = _find_bash_executable()
    if _is_windows() and not bash:
        msg = (
            "本机未找到 bash（Git Bash）。请安装 Git for Windows，"
            "或设置环境变量 BASH_PATH 指向 bash.exe"
        )
        if on_line:
            on_line(f"ERROR: {msg}")
        return 127, "", msg + "\n"

    script_path = ""
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".sh",
            delete=False,
            encoding="utf-8",
            newline="\n",
        ) as tmp:
            tmp.write("#!/usr/bin/env bash\n")
            tmp.write("set -e\n")
            for key, val in _env_for_shell_export(env).items():
                tmp.write(f"export {key}={shlex.quote(val)}\n")
            tmp.write(script)
            if not script.endswith("\n"):
                tmp.write("\n")
            script_path = tmp.name

        bash_bin = bash or "bash"
        argv = [bash_bin, script_path]
        if on_line:
            return _run_argv_stream(argv, cwd=cwd, env=env, on_line=on_line, run_id=run_id)
        code, out, err = _run_argv_stream(argv, cwd=cwd, env=env, on_line=None, run_id=run_id)
        return code, out, err
    finally:
        if script_path:
            try:
                os.unlink(script_path)
            except OSError:
                pass


def run_build_script(
    script: str,
    *,
    cwd: Path,
    env: dict[str, str],
    on_line: Callable[[str], None] | None = None,
    workspace_label: str | None = None,
    run_id: int | None = None,
) -> tuple[int, str, str]:
    needs_docker = bool(re.search(r"\bdocker\b", script, re.IGNORECASE))
    docker_bin = shutil.which("docker") or ""
    if needs_docker:
        label = workspace_label or cwd.name
        if not docker_bin:
            msg = (
                "Worker 未找到 docker 命令：请重建 backend/celery 镜像（Dockerfile 已内置 docker CLI），"
                "并确认 celery 已挂载 /var/run/docker.sock"
            )
            if on_line:
                on_line(f"ERROR: {msg}")
            return 127, "", msg + "\n"
        daemon_err = _check_docker_daemon(docker_bin)
        if daemon_err:
            if on_line:
                on_line(f"ERROR: {daemon_err}")
            return 125, "", daemon_err + "\n"
        if _script_needs_registry_login(script):
            code, out, err = _docker_registry_login(
                env,
                docker_bin=docker_bin,
                on_line=on_line,
                label=workspace_label or cwd.name,
            )
            if code != 0:
                return code, out, err
            script = _strip_script_docker_login(script)
    if _is_windows() and (_looks_like_powershell(script) or not _find_bash_executable()):
        return run_powershell_script(
            script,
            cwd=cwd,
            env=env,
            on_line=on_line,
            workspace_label=workspace_label,
            run_id=run_id,
        )
    return run_shell_script(
        script,
        cwd=cwd,
        env=env,
        on_line=on_line,
        workspace_label=workspace_label,
        run_id=run_id,
    )


def _is_valid_data_bind_source(source: str) -> bool:
    if not source or source in ("/", "/dev/null"):
        return False
    # 块设备（如 /dev/vda1）不能作为目录 bind mount
    if re.match(r"^/dev/(v[d-z]|sd|nvme|mapper|loop|xvd)", source):
        return False
    return True


def _normalize_mount_point(path: str) -> str:
    return path.rstrip("/") or "/"


def _detect_app_data_host_path() -> str | None:
    """从 /proc/self/mountinfo 解析 /app/data 在宿主机上的路径（bind 目录或命名卷 _data）。"""
    mountinfo = Path("/proc/self/mountinfo")
    if not mountinfo.exists():
        return None
    data_targets = {
        _normalize_mount_point("/app/data"),
        _normalize_mount_point(str(CONTAINER_DATA_ROOT.resolve())),
    }
    for line in mountinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
        parts = line.split()
        if len(parts) < 5:
            continue
        mount_point = _normalize_mount_point(parts[4])
        if mount_point not in data_targets:
            continue

        # bind 挂载：root 字段通常是宿主机绝对路径（如 /data/opsplatform/backend_data）
        root = parts[3]
        if root.startswith("/") and root not in ("/",) and _is_valid_data_bind_source(root):
            return root.rstrip("/")

        if " - " not in line:
            continue
        tail = line.split(" - ", 1)[1].split()
        if len(tail) < 2:
            continue
        fstype, source = tail[0], tail[1]
        if fstype == "bind" and _is_valid_data_bind_source(source):
            return source.rstrip("/")
        if "/volumes/" in source and "/_data" in source and _is_valid_data_bind_source(source):
            return source.rstrip("/")
    return None


def _detect_docker_volume_name() -> str | None:
    source = _detect_app_data_host_path()
    if not source:
        return None
    match = re.search(r"/volumes/([^/]+)/_data/?$", source)
    return match.group(1) if match else None


def _resolve_docker_workspace(cwd: Path) -> tuple[list[str], str, str]:
    """返回 (docker -v 参数列表, 容器内工作目录, 日志用挂载说明)。"""
    resolved = cwd.resolve()
    try:
        rel = resolved.relative_to(CONTAINER_DATA_ROOT.resolve())
    except ValueError as exc:
        raise RuntimeError(f"Workspace 不在 {CONTAINER_DATA_ROOT} 下: {resolved}") from exc
    rel_posix = rel.as_posix()
    mount_target = "/app/data"
    workdir = f"{mount_target}/{rel_posix}"

    host_root = (settings.build_host_data_path or "").strip() or (_detect_app_data_host_path() or "")
    if host_root and _is_valid_data_bind_source(host_root):
        host_data = str(Path(host_root))
        return (
            ["-v", f"{host_data}:{mount_target}"],
            workdir,
            f"bind:{host_data}/{rel_posix}",
        )

    vol_name = _detect_docker_volume_name()
    if vol_name:
        return (
            ["-v", f"{vol_name}:{mount_target}"],
            workdir,
            f"volume:{vol_name}/{rel_posix}",
        )

    raise RuntimeError(
        "无法解析 Workspace 的 Docker 挂载。"
        f"当前 /app/data 宿主机路径未能自动识别；"
        f"请在根目录 .env 设置 BUILD_HOST_DATA_PATH=/data/opsplatform/backend_data "
        f"（与 compose 中 volumes 左侧路径一致）。"
    )


def _docker_host_path(path: Path) -> str:
    """容器内 Celery 调用 docker run -v 时，映射为宿主机路径（仅供兼容）。"""
    _, _, label = _resolve_docker_workspace(path)
    return label


def _docker_sock_path() -> Path | None:
    for p in (Path("/var/run/docker.sock"), Path("/run/docker.sock")):
        if p.is_socket():
            return p
    return None


def _compile_container_docker_sock_args() -> list[str]:
    """挂载 docker.sock 与 socket 组（CLI 通过 workspace/.ops-docker 提供，避免 SELinux bind mount 问题）。"""
    args: list[str] = []
    sock = _docker_sock_path()
    if sock:
        args.extend(["-v", f"{sock}:{sock}:rw"])
    gid = (os.environ.get("DOCKER_GID") or "").strip()
    if not gid and sock:
        try:
            gid = str(os.stat(sock).st_gid)
        except OSError:
            gid = ""
    if gid:
        args.extend(["--group-add", gid])
    return args


def _stage_docker_cli_in_workspace(cwd: Path, docker_bin: str) -> Path:
    """将 Worker 的 docker 静态二进制复制到 workspace（与代码同卷，编译容器内可直接执行）。"""
    cli_dir = cwd / ".ops-docker"
    cli_dir.mkdir(parents=True, exist_ok=True)
    cli_path = cli_dir / "docker"
    src = Path(docker_bin).resolve()
    if not src.is_file():
        raise RuntimeError(f"Worker docker 二进制不存在: {src}")
    try:
        src_size = src.stat().st_size
        if not cli_path.is_file() or cli_path.stat().st_size != src_size:
            shutil.copy2(src, cli_path)
        cli_path.chmod(0o755)
    except OSError as exc:
        raise RuntimeError(f"无法将 docker CLI 写入 workspace: {exc}") from exc
    return cli_path


def _docker_script_bootstrap(container_workdir: str) -> str:
    ops_dir = f"{container_workdir.rstrip('/')}/.ops-docker"
    return (
        f'export PATH="{ops_dir}:$PATH"\n'
        "if ! command -v docker >/dev/null 2>&1; then\n"
        '  echo "ERROR: 编译容器内找不到 docker CLI"\n'
        '  echo "PATH=$PATH"\n'
        f'  ls -la "{ops_dir}" 2>&1 || true\n'
        "  exit 127\n"
        "fi\n"
    )


def _check_docker_daemon(docker_bin: str) -> str | None:
    sock_paths = [
        Path("/var/run/docker.sock"),
        Path("/run/docker.sock"),
    ]
    if not any(p.exists() for p in sock_paths):
        return (
            "未挂载 Docker 套接字：请在 docker-compose.prod.yml 的 backend 与 celery 服务均添加 "
            "volumes: [/var/run/docker.sock:/var/run/docker.sock]，并设置 DOCKER_GID，然后执行 "
            "docker compose -f docker-compose.prod.yml up -d --force-recreate backend celery"
        )
    code, out, err = _run_argv([docker_bin, "info"], timeout=15)
    if code == 0:
        return None
    detail = (err or out or "").strip()
    return (
        "无法连接 Docker daemon（docker info 失败）。"
        "请确认：① 宿主机 Docker 已启动；② backend/celery 已挂载 docker.sock 并 force-recreate；"
        "③ 若仍 permission denied，重建 backend 镜像（entrypoint 会将 app 用户加入 docker.sock 组）。"
        f"{(' 详情: ' + detail) if detail else ''}"
    )


def _validate_container_image(image: str) -> str:
    name = (image or "").strip()
    if not name:
        raise ValueError("编译镜像不能为空")
    if len(name) > 256:
        raise ValueError("编译镜像名称过长")
    return assert_docker_image_ref(name)


def run_build_script_in_container(
    image: str,
    script: str,
    *,
    cwd: Path,
    env: dict[str, str],
    on_line: Callable[[str], None] | None = None,
    workspace_label: str | None = None,
    run_id: int | None = None,
) -> tuple[int, str, str]:
    label = workspace_label or cwd.name
    image = _validate_container_image(image)
    docker_bin = shutil.which("docker")
    if not docker_bin:
        msg = (
            "未找到 docker 命令：请使用 INSTALL_DOCKER=1 构建 backend 镜像，"
            "并为 celery 挂载 /var/run/docker.sock"
        )
        if on_line:
            on_line(f"ERROR: {msg}")
        return 127, "", msg + "\n"

    daemon_err = _check_docker_daemon(docker_bin)
    if daemon_err:
        if on_line:
            on_line(f"ERROR: {daemon_err}")
        return 125, "", daemon_err + "\n"

    needs_docker = bool(re.search(r"\bdocker\b", script, re.IGNORECASE))
    if needs_docker and not _docker_sock_path():
        msg = (
            "脚本含 docker 命令，但未挂载 docker.sock：请在 celery 服务添加 "
            "volumes: [/var/run/docker.sock:/var/run/docker.sock] 并设置 DOCKER_GID"
        )
        if on_line:
            on_line(f"ERROR: {msg}")
        return 125, "", msg + "\n"

    cwd.mkdir(parents=True, exist_ok=True)
    script = script.replace("\r\n", "\n").replace("\r", "\n")
    registry_docker_config = ""
    needs_registry_config = False
    if needs_docker and _script_needs_registry_login(script):
        cfg_dir = _write_docker_registry_config(cwd, env)
        if not cfg_dir:
            msg = "脚本含 docker pull/push/login，但任务环境未绑定镜像仓库或缺少用户名/密码"
            if on_line:
                on_line(f"ERROR: {msg}")
            return 1, "", msg + "\n"
        script = _strip_script_docker_login(script)
        needs_registry_config = True
    try:
        vol_args, container_workdir, mount_label = _resolve_docker_workspace(cwd)
    except RuntimeError as exc:
        msg = str(exc)
        if on_line:
            on_line(f"ERROR: {msg}")
        return 125, "", msg + "\n"
    if needs_registry_config:
        registry_docker_config = (
            f'export DOCKER_CONFIG="{container_workdir.rstrip("/")}/.ops-registry"\n'
        )

    docker_run_args: list[str] = []
    docker_bootstrap = ""
    if needs_docker:
        try:
            cli_path = _stage_docker_cli_in_workspace(cwd, docker_bin)
        except RuntimeError as exc:
            msg = str(exc)
            if on_line:
                on_line(f"ERROR: {msg}")
            return 125, "", msg + "\n"
        docker_run_args = _compile_container_docker_sock_args()
        docker_bootstrap = _docker_script_bootstrap(container_workdir) + registry_docker_config

    script_text = (
        "#!/bin/sh\n"
        "set -e\n"
        + docker_bootstrap
        + "".join(
            f"export {key}={shlex.quote(val)}\n"
            for key, val in _env_for_shell_export(env).items()
        )
        + script
        + ("" if script.endswith("\n") else "\n")
    )

    # 官方 node/dotnet 等镜像 ENTRYPOINT 会走 node/docker-entrypoint，直接传 bash -s
    # 会导致 stdin 被 Node 当 JS 执行（SyntaxError: Unexpected identifier 'build'）。
    shell = "/bin/sh"
    argv = [docker_bin, "run", "--rm", "-i", "--entrypoint", shell]
    container_name: str | None = None
    if run_id is not None:
        container_name = compile_container_name(run_id)
        remove_compile_container(run_id)
        argv.extend(["--name", container_name])
    argv.extend([*vol_args, *docker_run_args, "-w", container_workdir])
    for key, val in _env_for_shell_export(env).items():
        argv.extend(["-e", f"{key}={val}"])
    argv.extend([image, "-s"])
    try:
        code, out, err = _run_docker_script_stream(
            argv,
            script_text,
            on_line=on_line,
            run_id=run_id,
            container_name=container_name,
        )
        return code, out, err
    except Exception as exc:
        msg = str(exc)
        if on_line:
            on_line(f"ERROR: {msg}")
        return 125, "", msg + "\n"


SCRIPT_SECTION_MARKERS: dict[str, tuple[str, str]] = {
    "编译": ("compile", "编译"),
    "发布": ("publish", "发布"),
}
_SCRIPT_MARKER_RE = re.compile(r"^\s*#\s*(编译|发布)\s*")


def parse_script_sections(script: str) -> list[tuple[str, str, str]]:
    """按 #编译 / #发布 注释拆分为 (step_key, label, body) 列表；无标记时整段为 script。"""
    script = script.replace("\r\n", "\n").replace("\r", "\n")
    sections: list[tuple[str, str, str]] = []
    preamble: list[str] = []
    current_key: str | None = None
    current_label: str | None = None
    current_lines: list[str] = []

    def flush() -> None:
        nonlocal current_key, current_label, current_lines
        if current_key and current_lines:
            body = "\n".join(current_lines).strip()
            if body:
                sections.append((current_key, current_label or current_key, body))
        current_key = None
        current_label = None
        current_lines = []

    for line in script.splitlines():
        match = _SCRIPT_MARKER_RE.match(line)
        if match:
            flush()
            marker = match.group(1)
            step_key, label = SCRIPT_SECTION_MARKERS[marker]
            current_key = step_key
            current_label = label
            if preamble:
                current_lines = preamble[:]
                preamble = []
            continue
        if current_key is None:
            preamble.append(line)
        else:
            current_lines.append(line)

    flush()

    if sections:
        return sections

    whole = script.strip()
    if whole:
        return [("script", "执行脚本", whole)]
    return []


def resolve_workdir(base: str, build_id: str) -> Path:
    base_path = Path(base).expanduser()
    if not base_path.is_absolute():
        base_path = BUILD_ROOT / base_path
    return base_path / build_id


def _safe_workspace_segment(name: str, *, fallback: str = "default") -> str:
    text = (name or "").strip() or fallback
    cleaned = re.sub(r"[^\w.\-]+", "_", text)
    return cleaned or fallback


def resolve_git_workspace(
    git_workdir: str | None,
    project_key: str,
    app_name: str,
    env_name: str,
    build_id: str = "",
) -> Path:
    custom = (git_workdir or "").strip()
    if custom:
        return resolve_workdir(custom, build_id)
    return (
        BUILD_ROOT
        / "workspace"
        / _safe_workspace_segment(project_key, fallback="project")
        / _safe_workspace_segment(app_name, fallback="app")
        / _safe_workspace_segment(env_name, fallback="env")
    )


def project_workspace_key(project_code: str | None, project_id: int | None) -> str:
    """Git Workspace 目录首段：优先项目 code，否则 project-{id}。"""
    code = (project_code or "").strip()
    if code:
        return _safe_workspace_segment(code, fallback="project")
    if project_id:
        return _safe_workspace_segment(f"project-{project_id}", fallback="project")
    return "project"


def detect_artifact_type(workdir: Path, configured: str, binary_path: str) -> tuple[str, str]:
    mode = (configured or "auto").strip().lower()
    if mode == "docker":
        return "docker", str(workdir)
    if mode == "binary":
        path = _resolve_artifact_path(workdir, binary_path)
        return "binary", str(path) if path else ""

    if (workdir / "Dockerfile").exists():
        return "docker", str(workdir)
    path = _resolve_artifact_path(workdir, binary_path)
    if path:
        return "binary", str(path)
    for pattern in ("dist/*", "build/*", "bin/*"):
        for item in workdir.glob(pattern):
            if item.is_file() and (os.access(item, os.X_OK) or item.suffix in (".exe",)):
                return "binary", str(item)
    return "binary", str(workdir)


def _resolve_artifact_path(workdir: Path, binary_path: str) -> Path | None:
    raw = (binary_path or "").strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = workdir / path
    return path if path.exists() else None


def docker_build_and_tag(workdir: Path, image: str) -> tuple[int, str, str]:
    image = assert_docker_image_ref(image)
    return _run_argv(["docker", "build", "-t", image, "."], cwd=workdir)


def docker_push(image: str) -> tuple[int, str, str]:
    image = assert_docker_image_ref(image)
    return _run_argv(["docker", "push", image])


def docker_run_local(app_name: str, image: str, run_options: str) -> tuple[int, str, str]:
    extra = split_docker_extra_args(run_options)
    rm_part = build_docker_rm_command(app_name)
    run_part = build_docker_run_command(app_name, image, extra)
    if _is_windows():
        return _run(f"{rm_part.replace('2>/dev/null || true', '2>nul')}; {run_part}")
    return _run(f"{rm_part}; {run_part}")
