"""K8s deployment service — kubectl subprocess wrapper with atomic rollback.

Replaces the previous Helm-based flow with direct kubectl operations.
Uses Jinja2 YAML templates rendered per AppEnv config.
Deploys with server-side dry-run validation first, then applies with
rollback tracking — if any resource fails to apply, previously-applied
resources are cleaned up automatically.
"""

import base64
import json
import logging
import subprocess
import tempfile
import time
from pathlib import Path

from jinja2 import Environment, FileSystemLoader

logger = logging.getLogger(__name__)

_TEMPLATES_DIR = Path(__file__).parent / "k8s_templates"
_env = Environment(loader=FileSystemLoader(str(_TEMPLATES_DIR)))


# ── kubectl invocation ──────────────────────────────────────────────────


def _kubectl_args(kubeconfig_path: str | None, context: str | None) -> list[str]:
    args = ["kubectl"]
    if kubeconfig_path:
        args.extend(["--kubeconfig", kubeconfig_path])
    if context:
        args.extend(["--context", context])
    return args


def _run_kubectl(
    kubeconfig: str | None,
    context: str | None,
    action: str,
    *kubectl_cmds: str,
    stdin_data: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Run a kubectl command and return the result."""
    args = _kubectl_args(kubeconfig, context)
    args.extend(kubectl_cmds)
    logger.info("Running kubectl %s: %s", action, " ".join(str(a) for a in args))
    return subprocess.run(
        args,
        input=stdin_data,
        capture_output=True,
        text=True,
        timeout=300,
        check=check,
    )


# ── naming ───────────────────────────────────────────────────────────────


def _deployment_name(env) -> str:
    """Deterministic K8s resource name for an AppEnv."""
    return f"{env.app.name}-{env.env_name}" if env.app else f"env-{env.id}"


_version_counter = 0


def _version_tag() -> str:
    """Unique version per deployment for blue-green / canary isolation."""
    global _version_counter
    _version_counter += 1
    return f"v{time.time_ns()}-{_version_counter}"  # nanosecond + counter guarantees uniqueness


# ── YAML rendering ──────────────────────────────────────────────────────


def _render_template(template_name: str, **kwargs) -> str:
    """Render a Jinja2 YAML template with the given variables."""
    template = _env.get_template(template_name)
    return template.render(**kwargs)


def _parse_volumes(env) -> list[dict] | None:
    """Extract K8s volume specs from the AppEnv volumes field."""
    if not env.volumes:
        return None
    result = []
    for vol_data in env.volumes:
        result.append({
            "name": vol_data.get("name", f"vol-{len(result)}"),
            "mount_path": vol_data.get("target") or vol_data.get("mount_path", ""),
            "sub_path": vol_data.get("sub_path"),
        })
    return result if result else None


def _deployment_vars(env) -> dict:
    """Template variables for deployment.yaml.j2."""
    return {
        "name": _deployment_name(env),
        "namespace": env.k8s_namespace or "default",
        "image": env.image_repo or "",
        "replicas": env.k8s_replicas or 1,
        "strategy": env.k8s_strategy or "rolling",
        "container_port": env.container_port,
        "health_check_path": env.k8s_health_check_path,
        "readiness_probe_delay": env.k8s_readiness_probe_delay,
        "env_vars": env.env_vars,
        "volumes": _parse_volumes(env),
        "image_pull_secret_name": env.image_pull_secret_name,
        "configmap_enabled": bool(env.k8s_configmap_enabled),
        "mount_path": env.k8s_volume_mount_path,
        "service_port": env.k8s_service_port or env.container_port,
        "canary_weight": env.k8s_canary_weight,
        "version": _version_tag(),
        "track": "canary" if env.k8s_strategy == "canary" else "stable",
    }


# ── manifest operations ─────────────────────────────────────────────────


def _apply_manifest(kubeconfig: str | None, context: str | None, yaml_content: str) -> None:
    """Apply a rendered YAML manifest via kubectl apply."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        tmp_path = f.name
    try:
        _run_kubectl(kubeconfig, context, "apply", "apply", "-f", tmp_path)
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _delete_manifest(kubeconfig: str | None, context: str | None, yaml_content: str) -> None:
    """Delete resources defined in a YAML manifest via kubectl delete."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        tmp_path = f.name
    try:
        _run_kubectl(kubeconfig, context, "delete", "delete", "-f", tmp_path, check=False)
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def _validate_manifest(kubeconfig: str | None, context: str | None, yaml_content: str) -> None:
    """Server-side dry-run validation — catches schema errors before any apply."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        f.write(yaml_content)
        tmp_path = f.name
    try:
        _run_kubectl(kubeconfig, context, "validate",
                     "apply", "-f", tmp_path, "--dry-run=server",
                     check=True)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr or exc.stdout or "unknown error"
        raise RuntimeError(f"K8s manifest validation failed: {detail}") from exc
    finally:
        Path(tmp_path).unlink(missing_ok=True)


# ── full environment deployment (atomic) ────────────────────────────────


def deploy_env(env, kubeconfig_path: str | None, context: str | None) -> None:
    """Apply all K8s resources for an AppEnv atomically.

    Flow: render all manifests → server-side dry-run all → apply in order →
    rollback applied resources on any failure.
    """
    ns = env.k8s_namespace or "default"
    name = _deployment_name(env)
    dvars = _deployment_vars(env)

    # Gather manifests to apply, skipping disabled features
    manifests: list[tuple[str, str]] = []  # (label, yaml_content)

    # Namespace is special — we do `kubectl create namespace --dry-run=client`
    # instead of a tracked manifest since it's idempotent and shared.
    _run_kubectl(kubeconfig_path, context, "ensure-ns",
                 "create", "namespace", ns, "--dry-run=client", "-o", "yaml",
                 stdin_data=None, check=False)
    apply_result = _run_kubectl(kubeconfig_path, context, "ensure-ns",
                                "create", "namespace", ns, "--dry-run=client", "-o", "yaml")
    ns_yaml = apply_result.stdout
    if ns_yaml.strip():
        _run_kubectl(kubeconfig_path, context, "apply-ns",
                     "apply", "-f", "-", stdin_data=ns_yaml)

    # ConfigMap
    if env.k8s_configmap_enabled and env.k8s_configmap_data:
        cm_yaml = _render_template(
            "configmap.yaml.j2",
            name=name, namespace=ns, data=env.k8s_configmap_data,
        )
        manifests.append(("ConfigMap", cm_yaml))

    # PVC
    if env.k8s_pvc_enabled and env.k8s_pvc_size:
        pvc_yaml = _render_template(
            "pvc.yaml.j2",
            name=name, namespace=ns,
            size=env.k8s_pvc_size,
            storage_class=env.k8s_pvc_storage_class,
        )
        manifests.append(("PVC", pvc_yaml))

    # Service
    if env.k8s_service_enabled and env.container_port:
        svc_yaml = _render_template(
            "service.yaml.j2",
            name=name, namespace=ns,
            service_type=env.k8s_service_type or "ClusterIP",
            service_port=env.k8s_service_port or env.container_port,
            container_port=env.container_port,
            strategy=env.k8s_strategy or "rolling",
            version=dvars["version"],
        )
        manifests.append(("Service", svc_yaml))

    # Deployment
    dep_yaml = _render_template("deployment.yaml.j2", **dvars)
    manifests.append(("Deployment", dep_yaml))

    # === Phase 1: validate all manifests (server-side dry-run) ===
    for label, yaml_content in manifests:
        _validate_manifest(kubeconfig_path, context, yaml_content)
        logger.info("Dry-run OK: %s", label)

    # === Phase 2: apply in order with rollback tracking ===
    applied: list[tuple[str, str]] = []
    try:
        for label, yaml_content in manifests:
            _apply_manifest(kubeconfig_path, context, yaml_content)
            applied.append((label, yaml_content))
            logger.info("Applied: %s", label)
    except Exception:
        logger.warning("Deployment failed — rolling back %d applied resource(s)", len(applied))
        # Rollback in reverse order
        for label, yaml_content in reversed(applied):
            try:
                _delete_manifest(kubeconfig_path, context, yaml_content)
                logger.info("Rolled back: %s", label)
            except Exception as rb_exc:
                logger.error("Rollback failed for %s: %s", label, rb_exc)
        raise


def rollback_env(env, kubeconfig_path: str | None, context: str | None, revision: int | None = None) -> None:
    """Rollback the K8s Deployment to a previous revision."""
    name = _deployment_name(env)
    ns = env.k8s_namespace or "default"

    cmd = ["rollout", "undo", f"deployment/{name}", "-n", ns]
    if revision:
        cmd.extend(["--to-revision", str(revision)])
    _run_kubectl(kubeconfig_path, context, "rollback", *cmd)


def ensure_docker_registry_secret(
    kubeconfig: str | None,
    context: str | None,
    namespace: str,
    secret_name: str,
    registry_url: str,
    username: str,
    password: str,
) -> str:
    """Create or update a Docker registry secret in the K8s namespace.

    Password is written to a temp file and imported via ``--from-file``,
    **never** passed as a CLI argument, so it won't leak through ``ps``.
    Returns the secret name so callers can reference it in imagePullSecrets.
    """
    args = _kubectl_args(kubeconfig, context)

    # Build Docker config JSON — avoids exposing password in process args
    auth = base64.b64encode(f"{username}:{password}".encode()).decode()
    docker_config = {
        "auths": {
            registry_url: {
                "username": username,
                "password": password,
                "auth": auth,
            }
        }
    }

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".dockerconfig.json", delete=False, encoding="utf-8",
        ) as f:
            json.dump(docker_config, f)
            tmp_path = f.name

            cmd = [
                *args,
                "create", "secret", "generic", secret_name,
                "--namespace", namespace,
                f"--from-file=.dockerconfigjson={tmp_path}",
                "--type=kubernetes.io/dockerconfigjson",
                "--dry-run=client", "-o", "yaml",
            ]
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=60, check=True,
            )

        # Pipe to kubectl apply for idempotent create-or-update
        apply_args = [*args, "apply", "-f", "-"]
        apply_result = subprocess.run(
            apply_args,
            input=result.stdout,
            capture_output=True, text=True, timeout=60, check=True,
        )
        logger.info("Docker registry secret %s/%s ensured: %s", namespace, secret_name, apply_result.stdout.strip())
    except subprocess.CalledProcessError as exc:
        logger.warning("Failed to ensure docker-registry secret %s/%s: %s", namespace, secret_name, exc.stderr)
    finally:
        if tmp_path:
            Path(tmp_path).unlink(missing_ok=True)
    return secret_name


def get_deployment_status(env, kubeconfig_path: str | None, context: str | None) -> dict:
    """Get the rollout status of a K8s Deployment."""
    name = _deployment_name(env)
    ns = env.k8s_namespace or "default"
    try:
        result = _run_kubectl(
            kubeconfig_path, context, "rollout-status",
            "rollout", "status", f"deployment/{name}", "-n", ns,
            check=False,  # don't fail on non-zero exit from rollout status
        )
        out = result.stdout or result.stderr
        return {"status": "progressing" if "waiting" in (out or "") else "ready", "detail": out}
    except subprocess.TimeoutExpired:
        return {"status": "unknown", "detail": "timeout"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}
