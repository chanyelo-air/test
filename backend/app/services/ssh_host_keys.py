"""SSH 主机指纹持久化，降低 MITM 风险。"""

from __future__ import annotations

import logging
from pathlib import Path

import paramiko

from app.core.config import settings

logger = logging.getLogger(__name__)

KNOWN_HOSTS_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "ssh_known_hosts"

_USER_CONNECT_FAIL = "连接主机失败，请稍后重试或联系管理员"
_USER_READ_FAIL = "终端读取异常，连接已断开"
_USER_SESSION_FAIL = "终端会话异常，请刷新页面后重试"


class _SaveHostKeyPolicy(paramiko.MissingHostKeyPolicy):
    def __init__(self, path: Path) -> None:
        self._path = path

    def missing_host_key(self, client, hostname, key) -> None:  # noqa: ANN001
        client.get_host_keys().add(hostname, key.get_name(), key)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        client.save_host_keys(str(self._path))


def configure_ssh_client(client: paramiko.SSHClient) -> None:
    KNOWN_HOSTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if KNOWN_HOSTS_PATH.exists():
        client.load_host_keys(str(KNOWN_HOSTS_PATH))
    if settings.ssh_strict_host_keys:
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
    else:
        client.set_missing_host_key_policy(_SaveHostKeyPolicy(KNOWN_HOSTS_PATH))


def format_ssh_connect_error(exc: BaseException) -> str:
    """供服务端日志使用的详细错误描述。"""
    msg = str(exc).strip()
    if "not found in known_hosts" in msg.lower():
        return (
            f"{msg}。"
            "生产环境已开启 SSH_STRICT_HOST_KEYS：请先在 backend 容器内执行 "
            f"`ssh-keyscan -p <端口> <主机> >> {KNOWN_HOSTS_PATH}` 录入指纹，"
            "或将根目录 .env 中 SSH_STRICT_HOST_KEYS 设为 false 后首次连接自动信任。"
        )
    return msg or exc.__class__.__name__


def user_safe_ssh_connect_error(exc: BaseException) -> str:
    """供 WebSocket 终端展示的安全文案，不暴露堆栈或内部细节。"""
    if isinstance(exc, ValueError):
        text = str(exc).strip()
        return f"连接主机失败：{text}" if text else _USER_CONNECT_FAIL

    msg = str(exc).lower()
    if "authentication" in msg or "auth failed" in msg:
        return "连接主机失败：SSH 认证失败，请检查凭证或联系管理员"
    if "not found in known_hosts" in msg or "host key" in msg:
        return "连接主机失败：主机 SSH 指纹未信任，请联系管理员录入"
    if "timeout" in msg or "timed out" in msg:
        return "连接主机失败：连接超时，请检查网络或主机状态"
    if "connection refused" in msg or "errno 111" in msg:
        return "连接主机失败：目标端口不可用"
    if "no route to host" in msg or "network is unreachable" in msg:
        return "连接主机失败：网络不可达，请检查路由或安全组"
    return _USER_CONNECT_FAIL


def log_ssh_connect_error(exc: BaseException, *, host_id: int | None = None, user_id: int | None = None) -> None:
    logger.error(
        "SSH connect failed host_id=%s user_id=%s: %s",
        host_id,
        user_id,
        format_ssh_connect_error(exc),
        exc_info=exc,
    )


def user_safe_terminal_read_error() -> str:
    return _USER_READ_FAIL


def user_safe_terminal_session_error() -> str:
    return _USER_SESSION_FAIL
