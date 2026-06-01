"""SSH 主机指纹持久化，降低 MITM 风险。"""

from __future__ import annotations

from pathlib import Path

import paramiko

from app.core.config import settings

KNOWN_HOSTS_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "ssh_known_hosts"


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
    msg = str(exc).strip()
    if "not found in known_hosts" in msg.lower():
        return (
            f"{msg}。"
            "生产环境已开启 SSH_STRICT_HOST_KEYS：请先在 backend 容器内执行 "
            f"`ssh-keyscan -p <端口> <主机> >> {KNOWN_HOSTS_PATH}` 录入指纹，"
            "或将根目录 .env 中 SSH_STRICT_HOST_KEYS 设为 false 后首次连接自动信任。"
        )
    return msg or exc.__class__.__name__
