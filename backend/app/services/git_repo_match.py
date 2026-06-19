"""Git 仓库地址规范化与 Webhook payload 归属校验。"""

from __future__ import annotations

from urllib.parse import urlparse


def normalize_git_repo_identity(url: str) -> str | None:
    """统一为 host/path（小写），便于比较 https / ssh / .git 差异。"""
    raw = (url or "").strip()
    if not raw:
        return None
    if raw.startswith("git@"):
        rest = raw[4:]
        if ":" not in rest:
            return None
        host, path = rest.split(":", 1)
        path = path.strip("/").removesuffix(".git")
        return f"{host.strip().lower()}/{path.lower()}" if path else None
    if raw.startswith("ssh://"):
        parsed = urlparse(raw)
        host = (parsed.hostname or "").lower()
        if not host:
            return None
        if parsed.port:
            host = f"{host}:{parsed.port}"
        path = (parsed.path or "").strip("/").removesuffix(".git")
        return f"{host}/{path.lower()}" if path else None
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = (parsed.hostname or "").lower()
    if not host:
        return None
    if parsed.port:
        host = f"{host}:{parsed.port}"
    path = (parsed.path or "").strip("/").removesuffix(".git")
    return f"{host}/{path.lower()}" if path else None


def extract_payload_repo_identities(payload: dict) -> list[str]:
    repo = payload.get("repository")
    if not isinstance(repo, dict):
        return []
    identities: list[str] = []
    for key in ("clone_url", "ssh_url", "git_url", "html_url"):
        value = repo.get(key)
        if isinstance(value, str):
            ident = normalize_git_repo_identity(value)
            if ident and ident not in identities:
                identities.append(ident)
    return identities


def repo_matches_env(payload: dict, env_repo_url: str) -> bool:
    expected = normalize_git_repo_identity(env_repo_url)
    if not expected:
        return True
    payload_idents = extract_payload_repo_identities(payload)
    if not payload_idents:
        return True
    return expected in payload_idents
