"""出站 URL 安全校验，降低 SSRF 风险。"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata",
    }
)


class UnsafeUrlError(ValueError):
    pass


def _hostname_blocked(host: str) -> bool:
    h = host.lower().rstrip(".")
    if h in _BLOCKED_HOSTNAMES:
        return True
    if h.endswith(".localhost") or h.endswith(".local"):
        return True
    return False


def _ip_blocked(ip: ipaddress._BaseAddress) -> bool:
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved:
        return True
    if isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("0.0.0.0/8"):
        return True
    return False


def _check_ip(ip: ipaddress._BaseAddress) -> None:
    if _ip_blocked(ip):
        raise UnsafeUrlError("禁止访问内网、回环或保留地址")


def _resolve_host_ips(host: str, port: int) -> list[ipaddress._BaseAddress]:
    ips: list[ipaddress._BaseAddress] = []
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"无法解析主机名: {host}") from exc
    for info in infos:
        addr = info[4][0]
        try:
            ips.append(ipaddress.ip_address(addr))
        except ValueError:
            continue
    if not ips:
        raise UnsafeUrlError(f"无法解析主机名: {host}")
    return ips


def assert_safe_webhook_url(url: str) -> str:
    """Webhook 仅允许 HTTPS，且目标不得为内网/本机。"""
    raw = (url or "").strip()
    if not raw:
        raise UnsafeUrlError("Webhook URL 不能为空")

    parsed = urlparse(raw)
    if parsed.scheme != "https":
        raise UnsafeUrlError("Webhook 须使用 HTTPS")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("Webhook URL 不得包含用户信息")
    host = parsed.hostname
    if not host:
        raise UnsafeUrlError("Webhook URL 无效")

    if _hostname_blocked(host):
        raise UnsafeUrlError("禁止访问本机或内网主机名")

    port = parsed.port or 443
    try:
        literal = ipaddress.ip_address(host)
        _check_ip(literal)
    except ValueError:
        for ip in _resolve_host_ips(host, port):
            _check_ip(ip)

    return raw
