"""出站 URL 安全校验，降低 SSRF 与 DNS Rebinding 风险。"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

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


@dataclass(frozen=True)
class SafeWebhookTarget:
    """已通过 IP 校验的 Webhook 目标；实际连接应使用 pinned_ip + Host 头。"""

    original_url: str
    hostname: str
    port: int
    path_with_query: str
    pinned_ip: str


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


def _path_with_query(parsed) -> str:
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return path


def resolve_safe_webhook_target(url: str) -> SafeWebhookTarget:
    """解析并校验 Webhook URL，返回用于固定 IP 连接的目标信息。"""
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
        pinned_ip = str(literal)
    except ValueError:
        resolved = _resolve_host_ips(host, port)
        for ip in resolved:
            _check_ip(ip)
        pinned_ip = str(resolved[0])

    return SafeWebhookTarget(
        original_url=raw,
        hostname=host,
        port=port,
        path_with_query=_path_with_query(parsed),
        pinned_ip=pinned_ip,
    )


def assert_safe_webhook_url(url: str) -> str:
    """Webhook 仅允许 HTTPS，且目标不得为内网/本机（保存配置时校验）。"""
    return resolve_safe_webhook_target(url).original_url


def pinned_webhook_url(target: SafeWebhookTarget) -> str:
    if ":" in target.pinned_ip and not target.pinned_ip.startswith("["):
        host_part = f"[{target.pinned_ip}]"
    else:
        host_part = target.pinned_ip
    return f"https://{host_part}:{target.port}{target.path_with_query}"


def post_pinned_webhook(
    target: SafeWebhookTarget,
    *,
    json: dict | None = None,
    timeout: float = 10,
) -> httpx.Response:
    """向已校验 IP 发起 HTTPS 请求，SNI/Host 仍使用原域名，避免 DNS Rebinding。"""
    with httpx.Client(timeout=timeout) as client:
        return client.post(
            pinned_webhook_url(target),
            headers={"Host": target.hostname},
            json=json,
            extensions={"sni_hostname": target.hostname},
        )
