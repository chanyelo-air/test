from __future__ import annotations

import subprocess

import docker
from fastapi import HTTPException

from app.services.docker_client import get_docker_client


def _service_name(project: str, service: str) -> str:
    return f"{project}_{service}"


def scale_service(project: str, service: str, replicas: int) -> dict:
    client = get_docker_client()
    full_name = _service_name(project, service)
    try:
        svc = client.services.get(full_name)
    except docker.errors.NotFound as err:
        raise HTTPException(404, f"Service {full_name} not found") from err
    svc.scale(replicas)
    return {"service": full_name, "replicas": replicas, "status": "scaled"}


def get_stack_services(project: str) -> list[dict]:
    client = get_docker_client()
    services = client.services.list(
        filters={"label": f"com.docker.stack.namespace={project}"}
    )
    result: list[dict] = []
    for s in services:
        attrs = s.attrs
        spec = attrs.get("Spec", {})
        task = spec.get("TaskTemplate", {}).get("ContainerSpec", {})
        svc_status = attrs.get("ServiceStatus", {})
        result.append({
            "id": s.id,
            "name": s.name,
            "mode": spec.get("Mode"),
            "replicas": svc_status.get("DesiredReplicas", 0),
            "running": svc_status.get("RunningReplicas", 0),
            "image": task.get("Image", ""),
            "updated_at": attrs.get("UpdatedAt"),
        })
    return result


def deploy_stack(compose_file: str, project: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "stack", "deploy", "-c", compose_file, project, "--with-registry-auth"],
        capture_output=True,
        text=True,
        check=True,
    )


def get_service_logs(service_name: str, tail: int = 100) -> str:
    client = get_docker_client()
    try:
        svc = client.services.get(service_name)
    except docker.errors.NotFound as err:
        raise HTTPException(404, f"Service {service_name} not found") from err
    logs_iter = svc.logs(tail=tail, follow=False, stdout=True, stderr=True)
    if isinstance(logs_iter, bytes):
        return logs_iter.decode("utf-8", errors="replace")
    return "".join(logs_iter)
