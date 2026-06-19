"""出站 URL 安全校验，降低 SSRF 与 DNS Rebinding 风险。"""

from __future__ import annotations

import http.client as http_client
import ipaddress
import json as json_mod
import ssl as ssl_mod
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


def check_database_host(host: str, port: int) -> None:
    """校验数据库主机地址是否安全（仅拦回环/链路本地，允许内网）。"""
    if _hostname_blocked(host):
        raise UnsafeUrlError("禁止使用本地回环主机名")
    try:
        ips = _resolve_host_ips(host, port)
        for ip in ips:
            if ip.is_loopback or ip.is_link_local:
                raise UnsafeUrlError("禁止访问回环或链路本地地址")
    except socket.gaierror:
        raise UnsafeUrlError(f"无法解析主机地址: {host}") from None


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


def post_pinned_webhook(
    target: SafeWebhookTarget,
    *,
    json: dict | None = None,
    timeout: float = 10,
) -> httpx.Response:
    """
    向已校验 IP 发起 HTTPS 请求，SNI/Host 仍使用原域名，避免 DNS Rebinding。

    httpx 0.28 的 ``sni_hostname`` extension 仅影响 TLS SNI 字段，不影响证书验证时的
    server_hostname，导致连接到 IP 地址时 SSL 握手失败。改用 Python 标准库的
    ``http.client.HTTPSConnection`` 并手动设置 ``server_hostname`` 为原始域名，
    使证书验证与 SNI 均使用正确的域名。
    """
    raw_sock = socket.create_connection(
        (target.pinned_ip, target.port), timeout=timeout
    )
    ctx = ssl_mod.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl_mod.CERT_REQUIRED
    ssl_sock = ctx.wrap_socket(raw_sock, server_hostname=target.hostname)

    conn = http_client.HTTPSConnection(target.hostname, target.port, timeout=timeout)
    conn.sock = ssl_sock

    body = json_mod.dumps(json).encode() if json else b""
    conn.request(
        "POST",
        target.path_with_query,
        body=body,
        headers={
            "Host": target.hostname,
            "Content-Type": "application/json",
        },
    )

    resp = conn.getresponse()
    content = resp.read()

    response_headers = dict(resp.getheaders())
    request = httpx.Request(
        method="POST",
        url=target.original_url,
        headers={
            "Host": target.hostname,
            "Content-Type": "application/json",
        },
    )
    return httpx.Response(
        status_code=resp.status,
        headers=response_headers,
        content=content,
        request=request,
    )
