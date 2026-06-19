import shlex
import socket
from dataclasses import dataclass

import paramiko

from app.core.crypto import decrypt_secret
from app.models import Credential, CredentialType, Host, HostType
from app.services.ssh_host_keys import configure_ssh_client
from app.services.ssh_key import load_private_key


@dataclass
class SSHConnectionInfo:
    hostname: str
    port: int
    username: str
    private_key: str | None = None
    private_key_passphrase: str | None = None
    password: str | None = None


def _load_host_ssh(db, host: Host) -> SSHConnectionInfo:
    username = "root"
    private_key = None
    private_key_passphrase = None
    password = None
    if host.credential_id:
        cred = db.query(Credential).filter(Credential.id == host.credential_id).first()
        if cred:
            username = cred.username or "root"
            secret = decrypt_secret(cred.encrypted_payload)
            if cred.cred_type == CredentialType.SSH_KEY:
                private_key = secret
                if cred.encrypted_passphrase:
                    private_key_passphrase = decrypt_secret(cred.encrypted_passphrase)
            elif cred.cred_type == CredentialType.SSH_PASSWORD:
                password = secret
            else:
                password = secret
    return SSHConnectionInfo(
        hostname=host.hostname,
        port=host.port,
        username=username,
        private_key=private_key,
        private_key_passphrase=private_key_passphrase,
        password=password,
    )


def _resolve_pkey(info: SSHConnectionInfo) -> paramiko.PKey | None:
    if not info.private_key:
        return None
    return load_private_key(info.private_key, info.private_key_passphrase)


def open_ssh_client(
    db,
    host: Host,
    *,
    connect_timeout: float = 20.0,
) -> tuple[paramiko.SSHClient, paramiko.SSHClient | None]:
    """返回 (ssh_client, jump_client)。jump_client 必须保持引用直到会话结束。"""
    timeout = max(1.0, min(float(connect_timeout), 60.0))
    banner_timeout = timeout
    auth_timeout = timeout
    info = _load_host_ssh(db, host)
    if not info.private_key and not info.password:
        raise ValueError("主机未配置 SSH 凭证，请先在密钥中心绑定")

    pkey = _resolve_pkey(info)
    jump_client: paramiko.SSHClient | None = None
    sock = None

    if host.host_type == HostType.INTERNAL and host.jump_host_id:
        jump = db.query(Host).filter(Host.id == host.jump_host_id).first()
        if not jump:
            raise ValueError("内网主机未配置跳板机")
        jump_info = _load_host_ssh(db, jump)
        jump_pkey = _resolve_pkey(jump_info)
        if not jump_pkey and not jump_info.password:
            raise ValueError("跳板机未配置 SSH 凭证")
        jump_client = paramiko.SSHClient()
        configure_ssh_client(jump_client)
        jump_client.connect(
            hostname=jump_info.hostname,
            port=jump_info.port,
            username=jump_info.username,
            pkey=jump_pkey,
            password=jump_info.password,
            timeout=timeout,
            banner_timeout=banner_timeout,
            auth_timeout=auth_timeout,
        )
        transport = jump_client.get_transport()
        if not transport:
            jump_client.close()
            raise RuntimeError("跳板机 Transport 建立失败")
        dest_addr = (info.hostname, info.port)
        local_addr = ("127.0.0.1", 0)
        sock = transport.open_channel("direct-tcpip", dest_addr, local_addr)

    client = paramiko.SSHClient()
    configure_ssh_client(client)
    client.connect(
        hostname=info.hostname,
        port=info.port,
        username=info.username,
        pkey=pkey,
        password=info.password,
        sock=sock,
        timeout=timeout,
        banner_timeout=banner_timeout,
        auth_timeout=auth_timeout,
    )
    return client, jump_client


def close_ssh_client(client: paramiko.SSHClient | None, jump_client: paramiko.SSHClient | None) -> None:
    try:
        if client:
            client.close()
    except Exception:
        pass
    try:
        if jump_client:
            jump_client.close()
    except Exception:
        pass


def run_remote_command(db, host: Host, command: str, timeout: int = 120) -> tuple[int, str, str]:
    client, jump = open_ssh_client(db, host)
    try:
        _, stdout, stderr = client.exec_command(command, timeout=timeout)
        exit_code = stdout.channel.recv_exit_status()
        return exit_code, stdout.read().decode(), stderr.read().decode()
    finally:
        close_ssh_client(client, jump)


def run_remote_docker_login(
    db,
    host: Host,
    *,
    username: str,
    password: str,
    registry_host: str,
    timeout: int = 120,
) -> tuple[int, str, str]:
    """SSH 到目标机执行 docker login --password-stdin（非 TTY 安全登录）。"""
    registry_host = (registry_host or "").strip()
    user = (username or "").strip()
    if not registry_host or not user or not password:
        return 0, "", ""
    client, jump = open_ssh_client(db, host)
    try:
        cmd = f"docker login --username={shlex.quote(user)} --password-stdin {shlex.quote(registry_host)}"
        stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
        stdin.write(password)
        stdin.flush()
        stdin.channel.shutdown_write()
        exit_code = stdout.channel.recv_exit_status()
        return exit_code, stdout.read().decode(), stderr.read().decode()
    finally:
        close_ssh_client(client, jump)


def upload_remote_file(
    db,
    host: Host,
    local_path: str,
    remote_path: str,
    *,
    timeout: int = 300,
) -> tuple[int, str, str]:
    client, jump = open_ssh_client(db, host)
    try:
        sftp = client.open_sftp()
        try:
            remote_dir = remote_path.rsplit("/", 1)[0]
            if remote_dir:
                client.exec_command(f"mkdir -p {shlex.quote(remote_dir)}", timeout=timeout)
            sftp.put(local_path, remote_path)
        finally:
            sftp.close()
        return 0, f"uploaded {local_path} -> {remote_path}\n", ""
    except Exception as exc:
        return 1, "", str(exc)
    finally:
        close_ssh_client(client, jump)


def tcp_health_check(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
