from __future__ import annotations

import os

import docker
from docker import DockerClient
from docker.tls import TLSConfig

from app.core.config import settings

_client: DockerClient | None = None


def _build_tls_config() -> TLSConfig | None:
    if not settings.docker_host:
        return None
    if not settings.docker_tls_verify:
        return None
    ca_cert = settings.docker_ca_cert or os.environ.get("DOCKER_CERT_PATH", "")
    client_cert = settings.docker_client_cert or ""
    client_key = settings.docker_client_key or ""
    if client_cert and client_key:
        return TLSConfig(client_cert=(client_cert, client_key), ca_cert=ca_cert, verify=True)
    if ca_cert:
        return TLSConfig(ca_cert=ca_cert, verify=True)
    return None


def get_docker_client() -> DockerClient:
    global _client
    if _client is not None:
        return _client
    docker_host = settings.docker_host or os.environ.get("DOCKER_HOST", "")
    if docker_host:
        _client = docker.DockerClient(
            base_url=docker_host,
            tls=_build_tls_config(),
        )
    else:
        _client = docker.from_env()
    return _client


def reset_docker_client() -> None:
    global _client
    if _client:
        _client.close()
    _client = None
