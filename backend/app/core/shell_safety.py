"""Shell 命令拼接安全：标识符校验与 argv → 远程 shell 字符串。"""

from __future__ import annotations

import re
import shlex

# Docker 容器名（与 Docker 规则一致）
_DOCKER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$")

# 禁止进入 shell 的元字符（含换行、命令替换等）
_SHELL_METACHAR_RE = re.compile(r"[\s;|&`$<>(){}\\!\#*?\[\]\"'\n\r\x00]")

# docker run 额外参数 token（--restart=always、-p 8080:8080 等）
_DOCKER_FLAG_TOKEN_RE = re.compile(r"^[\w.\-:/=@,+\\%]+$")

_PORT_TOKEN_RE = re.compile(r"^[\w.\-]+$")
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ShellSafetyError(ValueError):
    """Shell 安全校验失败。"""


def assert_shell_safe_value(value: str, *, label: str = "值", max_len: int = 512) -> str:
    text = (value or "").strip()
    if not text:
        raise ShellSafetyError(f"{label}不能为空")
    if len(text) > max_len:
        raise ShellSafetyError(f"{label}过长（最多 {max_len} 字符）")
    if _SHELL_METACHAR_RE.search(text):
        raise ShellSafetyError(f"{label}含非法字符，不能包含 shell 元字符")
    return text


def assert_docker_container_name(name: str) -> str:
    text = (name or "").strip()
    if not text:
        raise ShellSafetyError("容器名不能为空")
    if not _DOCKER_NAME_RE.match(text):
        raise ShellSafetyError(
            f"容器名 {text!r} 无效，仅允许字母、数字、下划线、点、连字符，且须以字母或数字开头"
        )
    return text


def assert_docker_image_ref(image: str) -> str:
    text = (image or "").strip()
    if not text:
        raise ShellSafetyError("镜像引用不能为空")
    if len(text) > 512:
        raise ShellSafetyError("镜像引用过长")
    if _SHELL_METACHAR_RE.search(text):
        raise ShellSafetyError("镜像引用含非法 shell 字符")
    _assert_docker_tag_suffix(text)
    return text


def _assert_docker_tag_suffix(image: str) -> None:
    """校验镜像引用中的 tag 部分（registry/repo:tag）。"""
    if "@" in image:
        return
    if ":" not in image:
        return
    _, suffix = image.rsplit(":", 1)
    if not suffix:
        raise ShellSafetyError(
            "镜像 Tag 为空。推荐在 docker build -t 中使用 ${IMAGE_TAG}，"
            "或 ${REF}.${BUILD_ID}，勿用 ${TAG}.${REF}（分支发布时 TAG 可能为空）。"
        )
    if suffix.startswith(".") or suffix.startswith("-") or ".." in suffix:
        raise ShellSafetyError(
            f"镜像 Tag 无效: {suffix!r}。"
            "常见原因：脚本写了 ${TAG}.${REF} 或 ${TAG}.${BUILD_ID} 但 TAG 为空。"
            "请改用 docker build -t \"仓库:${IMAGE_TAG}\" 或 \"仓库:${REF}.${BUILD_ID}\"。"
        )


def assert_git_ref(ref: str) -> str:
    text = (value := (ref or "").strip())
    if not text:
        raise ShellSafetyError("Git 引用不能为空")
    if len(text) > 256:
        raise ShellSafetyError("Git 引用过长")
    if text.startswith("-") or text.startswith("."):
        raise ShellSafetyError("Git 引用格式无效")
    if _SHELL_METACHAR_RE.search(text):
        raise ShellSafetyError("Git 引用含非法 shell 字符")
    return value


def shell_join_argv(argv: list[str]) -> str:
    return " ".join(shlex.quote(str(a)) for a in argv)


def split_docker_extra_args(text: str) -> list[str]:
    raw = (text or "").strip()
    if not raw:
        return []
    try:
        tokens = shlex.split(raw, posix=True)
    except ValueError as exc:
        raise ShellSafetyError(f"启动参数解析失败: {exc}") from exc
    for token in tokens:
        if not _DOCKER_FLAG_TOKEN_RE.match(token):
            raise ShellSafetyError(f"启动参数含非法 token: {token!r}")
    return tokens


def parse_port_mapping(part: str) -> list[str]:
    part = part.strip()
    if not part:
        return []
    if ":" in part:
        host, container = part.split(":", 1)
        if not _PORT_TOKEN_RE.match(host) or not _PORT_TOKEN_RE.match(container):
            raise ShellSafetyError(f"端口映射无效: {part!r}")
        return ["-p", f"{host}:{container}"]
    if not _PORT_TOKEN_RE.match(part):
        raise ShellSafetyError(f"端口无效: {part!r}")
    return ["-p", f"{part}:{part}"]


def parse_docker_env_arg(key: str, value: str) -> list[str]:
    k = (key or "").strip()
    if not _ENV_KEY_RE.match(k):
        raise ShellSafetyError(f"环境变量名无效: {key!r}")
    v = assert_shell_safe_value(str(value), label=f"环境变量 {k} 的值", max_len=4096)
    return ["-e", f"{k}={v}"]


def parse_docker_volume_arg(source: str, target: str) -> list[str]:
    src = assert_shell_safe_value(str(source or ""), label="卷 source", max_len=1024)
    tgt = assert_shell_safe_value(str(target or ""), label="卷 target", max_len=1024)
    return ["-v", f"{src}:{tgt}"]


def parse_network_mode(mode: str) -> list[str]:
    text = assert_shell_safe_value(mode, label="网络模式", max_len=64)
    if text == "bridge":
        return []
    return ["--network", text]


def build_docker_pull_command(image: str) -> str:
    image = assert_docker_image_ref(image)
    return shell_join_argv(["docker", "pull", image])


def build_docker_rm_command(name: str, *, force: bool = True) -> str:
    name = assert_docker_container_name(name)
    argv = ["docker", "rm"]
    if force:
        argv.append("-f")
    argv.append(name)
    return shell_join_argv(argv) + " 2>/dev/null || true"


def build_docker_run_command(
    name: str,
    image: str,
    extra_args: list[str] | None = None,
    *,
    detach: bool = True,
) -> str:
    name = assert_docker_container_name(name)
    image = assert_docker_image_ref(image)
    argv: list[str] = ["docker", "run"]
    if detach:
        argv.append("-d")
    argv.extend(["--name", name])
    if extra_args:
        argv.extend(extra_args)
    argv.append(image)
    return shell_join_argv(argv)


def build_docker_backup_command(app_name: str) -> str:
    name = assert_docker_container_name(app_name)
    backup = f"{name}_backup"
    assert_docker_container_name(backup)
    q = shlex.quote(name)
    qb = shlex.quote(backup)
    return (
        f"docker ps -a --format '{{{{.Names}}}}' | grep -x {q} && "
        f"docker stop -t 10 {q} || true; "
        f"docker ps -a --format '{{{{.Names}}}}' | grep -x {q} && "
        f"docker rename {q} {qb} || true"
    )


def build_docker_rollback_command(app_name: str) -> str:
    name = assert_docker_container_name(app_name)
    backup = f"{name}_backup"
    assert_docker_container_name(backup)
    q = shlex.quote(name)
    qb = shlex.quote(backup)
    return (
        f"docker ps -a --format '{{{{.Names}}}}' | grep -x {qb} && "
        f"docker rename {qb} {q} && docker start {q} || true"
    )


_BUILD_NUMBER_RE = re.compile(r"^[A-Za-z0-9._\-]+$")
_IMAGE_REPO_RE = re.compile(r"^[a-z0-9][a-z0-9._\-/]*$", re.IGNORECASE)
_FORBIDDEN_SCRIPT_PLACEHOLDERS = ("{registry_password}", "{registry_username}")
_MAX_PIPELINE_SCRIPT_LEN = 256 * 1024


def assert_build_number(value: str, *, label: str = "构建号") -> str:
    text = (value or "").strip()
    if not text:
        raise ShellSafetyError(f"{label}不能为空")
    if len(text) > 64:
        raise ShellSafetyError(f"{label}过长")
    if not _BUILD_NUMBER_RE.match(text):
        raise ShellSafetyError(f"{label}格式无效")
    return text


def assert_path_literal(value: str, *, label: str = "路径", max_len: int = 2048) -> str:
    text = (value or "").strip()
    if not text:
        raise ShellSafetyError(f"{label}不能为空")
    if len(text) > max_len:
        raise ShellSafetyError(f"{label}过长（最多 {max_len} 字符）")
    if "\0" in text or "\n" in text or "\r" in text:
        raise ShellSafetyError(f"{label}含非法字符")
    if ".." in text:
        raise ShellSafetyError(f"{label}不能包含 ..")
    if re.search(r"[;|&`$(){}\\!\#'\"<>*?]", text):
        raise ShellSafetyError(f"{label}含非法 shell 字符")
    return text


def assert_git_repo_url(url: str) -> str:
    text = (url or "").strip()
    if not text:
        raise ShellSafetyError("Git 仓库地址不能为空")
    if len(text) > 2048:
        raise ShellSafetyError("Git 仓库地址过长")
    if re.search(r"[\s;|&`$(){}\\!\#'\"\n\r\x00<>]", text):
        raise ShellSafetyError("Git 仓库地址含非法字符")
    if not (
        text.startswith("http://")
        or text.startswith("https://")
        or text.startswith("git@")
        or text.startswith("ssh://")
    ):
        raise ShellSafetyError("Git 仓库地址格式无效")
    return text


def assert_image_repo_path(value: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ShellSafetyError("镜像仓库路径不能为空")
    if len(text) > 512:
        raise ShellSafetyError("镜像仓库路径过长")
    if _SHELL_METACHAR_RE.search(text):
        raise ShellSafetyError("镜像仓库路径含非法 shell 字符")
    if not _IMAGE_REPO_RE.match(text):
        raise ShellSafetyError("镜像仓库路径格式无效")
    return text


def assert_publish_target(value: str) -> str:
    text = (value or "").strip().lower()
    if text not in ("local", "remote"):
        raise ShellSafetyError("发布目标无效")
    return text


def assert_remote_hosts_literal(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        segments = part.split(":")
        if len(segments) != 3:
            raise ShellSafetyError(f"远程主机列表格式无效: {part!r}")
        name, host, port = segments
        assert_shell_safe_value(name, label="主机名", max_len=128)
        assert_shell_safe_value(host, label="主机地址", max_len=256)
        if not port.isdigit() or not (1 <= int(port) <= 65535):
            raise ShellSafetyError(f"端口无效: {port!r}")
    return text


def assert_registry_literal(value: str, *, label: str, max_len: int = 512) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if len(text) > max_len:
        raise ShellSafetyError(f"{label}过长")
    if _SHELL_METACHAR_RE.search(text):
        raise ShellSafetyError(f"{label}含非法 shell 字符")
    return text


def validate_user_pipeline_script(script: str | None, *, label: str, required: bool = False) -> None:
    """保存任务脚本时校验：长度、非法字符、禁止在脚本内嵌密码占位符。"""
    text = (script or "").strip()
    if not text:
        if required:
            raise ShellSafetyError(f"{label}不能为空")
        return
    if len(text) > _MAX_PIPELINE_SCRIPT_LEN:
        raise ShellSafetyError(f"{label}过长（最多 {_MAX_PIPELINE_SCRIPT_LEN // 1024}KB）")
    if "\0" in text:
        raise ShellSafetyError(f"{label}含非法字符")
    for placeholder in _FORBIDDEN_SCRIPT_PLACEHOLDERS:
        if placeholder in text:
            raise ShellSafetyError(
                f"{label}请勿使用 {placeholder}，仓库凭据由平台在 Worker/编译容器侧 docker login，"
                "脚本内请直接使用 docker pull/push"
            )


def validate_script_context(ctx: dict[str, str]) -> None:
    """占位符替换进用户脚本前，校验全部字段不含 shell 元字符。"""
    assert_docker_container_name(ctx.get("{app_name}", ""))
    assert_shell_safe_value(ctx.get("{env_name}", ""), label="任务环境", max_len=64)

    project_code = (ctx.get("{project_code}") or "").strip()
    if project_code:
        assert_shell_safe_value(project_code, label="项目标识", max_len=64)

    for key, label in (("{build_id}", "构建号"), ("{build_number}", "构建号")):
        val = (ctx.get(key) or "").strip()
        if val:
            assert_build_number(val, label=label)

    for key in ("{ref}", "{tag}", "{branch}", "{git_tag}", "{image_tag}"):
        val = (ctx.get(key) or "").strip()
        if val:
            assert_git_ref(val)

    workdir = (ctx.get("{workdir}") or "").strip()
    if workdir:
        assert_path_literal(workdir, label="工作目录")

    repo_url = (ctx.get("{repo_url}") or "").strip()
    if repo_url:
        assert_git_repo_url(repo_url)

    publish_target = (ctx.get("{publish_target}") or "").strip()
    if publish_target:
        assert_publish_target(publish_target)

    remote_hosts = (ctx.get("{remote_hosts}") or "").strip()
    if remote_hosts:
        assert_remote_hosts_literal(remote_hosts)

    build_container_image = (ctx.get("{build_container_image}") or "").strip()
    if build_container_image:
        assert_docker_image_ref(build_container_image)

    assert_registry_literal(ctx.get("{registry_host}", ""), label="镜像仓库主机")
    assert_registry_literal(ctx.get("{registry_namespace}", ""), label="镜像仓库命名空间", max_len=256)
    assert_registry_literal(ctx.get("{registry_url}", ""), label="镜像仓库 URL")
    assert_registry_literal(ctx.get("{registry_username}", ""), label="镜像仓库用户名", max_len=256)
    # registry_password 禁止写入脚本占位符，仅通过 export 环境变量注入


def render_script_safe(template: str, mapping: dict[str, str]) -> str:
    """校验占位符值后按 key 长度降序替换，敏感占位符自动 shlex.quote。"""
    validate_script_context(mapping)
    rendered = template or ""
    quoted_keys = frozenset({"{registry_password}"})
    for key in sorted(mapping.keys(), key=len, reverse=True):
        value = mapping[key]
        if key in quoted_keys and value:
            value = shlex.quote(value)
        rendered = rendered.replace(key, value)
    return rendered
