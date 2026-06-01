"""本机构建：运行时安装、Git 同步、编译脚本执行。"""

from __future__ import annotations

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

RUNTIME_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "runtimes"
BUILD_ROOT = Path(__file__).resolve().parent.parent.parent / "data" / "builds"

# Git / bash 等通常为 UTF-8；中文 Windows 上 PowerShell 控制台输出为 GBK(cp936)
_SUBPROCESS_UTF8 = {"encoding": "utf-8", "errors": "replace"}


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


def _run(cmd: str, *, cwd: Path | None = None, env: dict[str, str] | None = None, timeout: int = 3600):
    merged = os.environ.copy()
    if env:
        merged.update(env)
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
    merged = os.environ.copy()
    if env:
        merged.update(env)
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
) -> tuple[int, str, str]:
    merged = os.environ.copy()
    if env:
        merged.update(env)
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
        msg = f"命令超时 ({timeout}s): {' '.join(argv)}\n"
        lines.append(msg)
        if on_line:
            on_line(msg.rstrip())
        return 124, "".join(lines), msg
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
    rendered = template or ""
    for key, value in mapping.items():
        rendered = rendered.replace(key, value)
    return rendered


def build_script_context(
    *,
    build_id: str,
    build_number: str = "",
    app_name: str,
    env_name: str,
    ref: str,
    ref_type: str,
    workdir: str,
    repo_url: str,
    publish_target: str,
    remote_hosts: str = "",
) -> dict[str, str]:
    tag = ref if ref_type == "tag" else ""
    branch = ref if ref_type == "branch" else ""
    return {
        "{build_id}": build_id,
        "{build_number}": build_number or build_id,
        "{ref}": ref,
        "{tag}": tag,
        "{branch}": branch,
        "{app_name}": app_name,
        "{env_name}": env_name,
        "{workdir}": workdir,
        "{repo_url}": repo_url,
        "{publish_target}": publish_target,
        "{remote_hosts}": remote_hosts,
    }


def script_env(context: dict[str, str]) -> dict[str, str]:
    ref = context.get("{ref}", "")
    tag = context.get("{tag}", "") or ref
    build_id = context.get("{build_id}", "")
    return {
        "BUILD_ID": build_id,
        "BUILD_NUMBER": context.get("{build_number}", build_id),
        "DEPLOY_REF": ref,
        "DEPLOY_TAG": context.get("{tag}", ""),
        "DEPLOY_BRANCH": context.get("{branch}", ""),
        "APP_NAME": context.get("{app_name}", ""),
        "ENV_NAME": context.get("{env_name}", ""),
        "GIT_WORKDIR": context.get("{workdir}", ""),
        "WORKSPACE": context.get("{workdir}", ""),
        "GIT_REPO_URL": context.get("{repo_url}", ""),
        "PUBLISH_TARGET": context.get("{publish_target}", ""),
        "REMOTE_HOSTS": context.get("{remote_hosts}", ""),
        # Jenkins / PowerShell 兼容（$env:tag、$env:build_id）
        "tag": tag,
        "build_id": build_id,
        "ref": ref,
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
            code, out, err = _run("go version")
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
            code, out, err = _run("node -v")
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
        code, out, err = _run("java -version")
        logs.append(out + err)
        if code != 0:
            raise RuntimeError("未找到 Java，请启用自动安装或手动安装")

    return env_patch, logs


def _install_go(version: str, dest: Path, plat: dict[str, str]) -> tuple[int, str, str]:
    if plat["os"] == "linux":
        arch = "amd64" if plat["arch"] in ("x86_64", "amd64") else "arm64"
        url = f"https://go.dev/dl/go{version}.linux-{arch}.tar.gz"
        tmp = dest / "go.tgz"
        code, out, err = _run(f"curl -fsSL {shlex.quote(url)} -o {shlex.quote(str(tmp))}")
        if code != 0:
            return code, out, err
        return _run(f"tar -C {shlex.quote(str(dest))} -xzf {shlex.quote(str(tmp))}")
    if plat["os"] == "windows":
        arch = "amd64" if plat["arch"] in ("x86_64", "amd64", "amd64") else "arm64"
        url = f"https://go.dev/dl/go{version}.windows-{arch}.zip"
        tmp = dest / "go.zip"
        code, out, err = _run(f"curl -fsSL {shlex.quote(url)} -o {shlex.quote(str(tmp))}")
        if code != 0:
            return code, out, err
        return _run(f"powershell -NoProfile -Command \"Expand-Archive -Force '{tmp}' '{dest}'\"")
    return 1, "", f"当前平台 {plat['os']} 暂不支持自动安装 Go，请手动安装\n"


def _install_node(version: str, dest: Path, plat: dict[str, str]) -> tuple[int, str, str]:
    if plat["os"] == "linux":
        arch = "x64" if plat["arch"] in ("x86_64", "amd64") else "arm64"
        url = f"https://nodejs.org/dist/v{version}.0/node-v{version}.0-linux-{arch}.tar.xz"
        tmp = dest / "node.txz"
        code, out, err = _run(f"curl -fsSL {shlex.quote(url)} -o {shlex.quote(str(tmp))}")
        if code != 0:
            return code, out, err
        dest.mkdir(parents=True, exist_ok=True)
        return _run(f"tar -xJf {shlex.quote(str(tmp))} -C {shlex.quote(str(dest))} --strip-components=1")
    if plat["os"] == "windows":
        arch = "x64" if plat["arch"] in ("x86_64", "amd64") else "arm64"
        url = f"https://nodejs.org/dist/v{version}.0/node-v{version}.0-win-{arch}.zip"
        tmp = dest / "node.zip"
        code, out, err = _run(f"curl -fsSL {shlex.quote(url)} -o {shlex.quote(str(tmp))}")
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
        for args, cmd in (
            (
                ["-C", str(workdir), "remote", "set-url", "origin", repo_url],
                f"+ git -C {shlex.quote(str(workdir))} remote set-url origin {shlex.quote(display_url)}",
            ),
            (
                ["-C", str(workdir), "fetch", "--all", "--tags", "--prune"],
                None,
            ),
        ):
            code, out, err = _run_git(args, on_line=on_line, log_cmd=cmd)
            if code != 0:
                return code, "".join(logs), err
            logs.append(out + err)
    else:
        clone_cmd = f"+ git clone {shlex.quote(display_url)} {shlex.quote(str(workdir))}"
        code, out, err = _run_git(
            ["clone", repo_url, str(workdir)],
            on_line=on_line,
            log_cmd=clone_cmd,
        )
        if code != 0:
            return code, out + err, err
        logs.append(out + err)
        code, out, err = _run_git(["-C", str(workdir), "fetch", "--all", "--tags", "--prune"], on_line=on_line)
        if code != 0:
            return code, "".join(logs), err
        logs.append(out + err)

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
    for key, val in env.items():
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

        cmd = f"{ps} -NoProfile -NonInteractive -ExecutionPolicy Bypass -File {script_path}"
        argv = [ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", script_path]
        if on_line:
            on_line(f"[{label}] $ {cmd}")
        return _run_argv_stream(
            argv,
            cwd=cwd,
            env=env,
            on_line=on_line,
            text_kwargs=_subprocess_console_text(),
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
            tmp.write("set -xe\n")
            for key, val in env.items():
                tmp.write(f"export {key}={shlex.quote(val)}\n")
            tmp.write(script)
            if not script.endswith("\n"):
                tmp.write("\n")
            script_path = tmp.name

        bash_bin = bash or "bash"
        cmd = f"{bash_bin} -xe {script_path}"
        argv = [bash_bin, "-xe", script_path]
        if on_line:
            on_line(f"[{label}] $ {cmd}")
        if on_line:
            return _run_argv_stream(argv, cwd=cwd, env=env, on_line=on_line)
        code, out, err = _run_argv_stream(argv, cwd=cwd, env=env, on_line=None)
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
) -> tuple[int, str, str]:
    if _is_windows() and (_looks_like_powershell(script) or not _find_bash_executable()):
        return run_powershell_script(
            script,
            cwd=cwd,
            env=env,
            on_line=on_line,
            workspace_label=workspace_label,
        )
    return run_shell_script(
        script,
        cwd=cwd,
        env=env,
        on_line=on_line,
        workspace_label=workspace_label,
    )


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


def resolve_git_workspace(git_workdir: str | None, app_name: str, build_id: str) -> Path:
    custom = (git_workdir or "").strip()
    if custom:
        return resolve_workdir(custom, build_id)
    return BUILD_ROOT / "workspace" / app_name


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
    return _run(f"docker build -t {shlex.quote(image)} .", cwd=workdir)


def docker_push(image: str) -> tuple[int, str, str]:
    return _run(f"docker push {shlex.quote(image)}")


def docker_run_local(app_name: str, image: str, run_options: str) -> tuple[int, str, str]:
    cmd = (
        f"docker rm -f {shlex.quote(app_name)} 2>nul || docker rm -f {shlex.quote(app_name)} 2>/dev/null || true; "
        f"docker run -d --name {shlex.quote(app_name)} {run_options} {shlex.quote(image)}"
    )
    return _run(cmd)
