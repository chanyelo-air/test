"""CMDB 主机连通性探测：TCP / SSH 探活。"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models import Host, HostType
from app.services.ssh_tunnel import close_ssh_client, open_ssh_client, tcp_health_check

logger = logging.getLogger(__name__)

# 固定 SSH 探活；主机未绑凭证时自动降级为 TCP 端口检测。
HOST_PROBE_METHOD = "ssh"


def probe_timeout_seconds(db: Session) -> float:
    from app.services.system_settings_service import get_cached

    try:
        timeout = float(get_cached("host_probe_timeout_seconds", db) or 5)
    except (TypeError, ValueError):
        timeout = 5.0
    return max(1.0, min(timeout, 30.0))


def _host_has_ssh_credential(db: Session, host: Host) -> bool:
    if not host.credential_id:
        return False
    from app.models import Credential, CredentialType

    cred = db.query(Credential).filter(Credential.id == host.credential_id).first()
    return bool(cred and cred.cred_type in (CredentialType.SSH_KEY, CredentialType.SSH_PASSWORD))


def _tcp_target(host: Host, db: Session) -> tuple[str, int]:
    if host.host_type == HostType.INTERNAL and host.jump_host_id:
        jump = db.query(Host).filter(Host.id == host.jump_host_id).first()
        if jump:
            return jump.hostname, jump.port
    return host.hostname, host.port


def probe_host_once(db: Session, host: Host, *, method: str = "ssh", timeout: float = 5.0) -> tuple[bool, str, str]:
    """探测单台主机，返回 (is_alive, probe_method, error_message)。"""
    method = (method or "ssh").strip().lower()
    use_ssh = method == "ssh" and _host_has_ssh_credential(db, host)
    if use_ssh:
        client = None
        jump = None
        ssh_timeout = max(1.0, min(float(timeout), 30.0))
        if host.host_type == HostType.INTERNAL and host.jump_host_id:
            ssh_timeout = max(1.0, ssh_timeout / 2)
        try:
            client, jump = open_ssh_client(db, host, connect_timeout=ssh_timeout)
            return True, "ssh", ""
        except Exception as exc:
            return False, "ssh", str(exc)
        finally:
            close_ssh_client(client, jump)

    target, port = _tcp_target(host, db)
    if tcp_health_check(target, port, timeout=timeout):
        note = "无 SSH 凭证，已使用 TCP 探测" if method == "ssh" else ""
        return True, "tcp", note
    return False, "tcp", f"TCP 连接 {target}:{port} 失败"


def _apply_probe_result(host: Host, is_alive: bool, probe_method: str, error: str) -> None:
    host.is_alive = is_alive
    host.last_probed_at = datetime.now(timezone.utc)
    meta = dict(host.meta or {})
    meta["probe_method"] = probe_method
    meta["probe_error"] = error or None
    host.meta = meta


def probe_host(db: Session, host: Host, *, method: str = "ssh", timeout: float = 5.0) -> dict:
    is_alive, probe_method, error = probe_host_once(db, host, method=method, timeout=timeout)
    _apply_probe_result(host, is_alive, probe_method, error)
    db.commit()
    db.refresh(host)
    return {
        "host_id": host.id,
        "host_name": host.name,
        "is_alive": is_alive,
        "probe_method": probe_method,
        "error": error or None,
        "last_probed_at": host.last_probed_at,
    }


def _probe_worker(host_id: int, method: str, timeout: float) -> dict:
    db = SessionLocal()
    try:
        host = db.query(Host).filter(Host.id == host_id).first()
        if not host:
            return {"host_id": host_id, "host_name": "", "is_alive": False, "probe_method": method, "error": "主机不存在"}
        return probe_host(db, host, method=method, timeout=timeout)
    finally:
        db.close()


def probe_hosts(
    db: Session,
    hosts: list[Host],
    *,
    method: str = "ssh",
    timeout: float = 5.0,
    max_workers: int = 8,
) -> dict:
    if not hosts:
        return {"total": 0, "online": 0, "offline": 0, "results": []}

    host_ids = [h.id for h in hosts]
    results: list[dict] = []
    workers = min(max_workers, max(1, len(host_ids)))

    if workers == 1:
        for host in hosts:
            results.append(probe_host(db, host, method=method, timeout=timeout))
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(_probe_worker, host_id, method, timeout): host_id for host_id in host_ids
            }
            for future in as_completed(futures):
                try:
                    results.append(future.result())
                except Exception as exc:
                    host_id = futures[future]
                    logger.exception("probe host %s failed", host_id)
                    results.append(
                        {
                            "host_id": host_id,
                            "host_name": "",
                            "is_alive": False,
                            "probe_method": method,
                            "error": str(exc),
                        }
                    )
        results.sort(key=lambda item: item["host_id"])

    online = sum(1 for item in results if item["is_alive"])
    return {
        "total": len(results),
        "online": online,
        "offline": len(results) - online,
        "results": results,
    }


def probe_all_hosts(db: Session, *, method: str = "ssh", timeout: float = 5.0) -> dict:
    hosts = db.query(Host).order_by(Host.id.asc()).all()
    return probe_hosts(db, hosts, method=method, timeout=timeout)
