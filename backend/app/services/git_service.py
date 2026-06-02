"""Git 仓库引用查询（tag / branch）与凭证。"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from urllib.parse import quote, urlparse, urlunparse

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret
from app.models import Credential, CredentialType
from app.services.ref_sort import sort_names_newest_first

_REF_SUFFIX = re.compile(r"\^\{\}$")
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0"}


@dataclass
class GitRef:
    name: str
    ref_type: str  # tag | branch


@dataclass
class GitAuth:
    username: str
    password: str


def _validate_repo_url(url: str) -> str:
    repo = (url or "").strip()
    if not repo:
        raise HTTPException(status_code=400, detail="Git 仓库地址不能为空")
    if len(repo) > 512:
        raise HTTPException(status_code=400, detail="Git 仓库地址过长")
    parsed = urlparse(repo)
    if parsed.scheme in ("http", "https", "git", "ssh") or repo.startswith("git@") or repo.startswith("ssh://"):
        return repo
    raise HTTPException(status_code=400, detail="Git 仓库地址格式无效，请使用 http(s):// 或 git@ 形式")


def build_authenticated_repo_url(repo_url: str, username: str | None, password: str | None) -> str:
    if not username or not password:
        return repo_url
    parsed = urlparse(repo_url)
    if parsed.scheme not in ("http", "https"):
        return repo_url
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    netloc = f"{quote(username, safe='')}:{quote(password, safe='')}@{host}"
    return urlunparse((parsed.scheme, netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))


def mask_repo_url(repo_url: str) -> str:
    parsed = urlparse(repo_url)
    if not parsed.username and not parsed.password:
        return repo_url
    host = parsed.hostname or ""
    if parsed.port:
        host = f"{host}:{parsed.port}"
    return urlunparse((parsed.scheme, host, parsed.path, parsed.params, parsed.query, parsed.fragment))


def resolve_git_auth(db: Session, credential_id: int | None) -> GitAuth | None:
    if not credential_id:
        return None
    cred = db.query(Credential).filter(Credential.id == credential_id).first()
    if not cred:
        return None
    if cred.cred_type != CredentialType.GIT_HTTP:
        return None
    password = decrypt_secret(cred.encrypted_payload)
    username = (cred.username or "").strip()
    if not username or not password:
        return None
    return GitAuth(username=username, password=password)


def resolve_authenticated_repo_url(db: Session, repo_url: str, credential_id: int | None) -> str:
    repo = _validate_repo_url(repo_url)
    auth = resolve_git_auth(db, credential_id)
    if not auth:
        return repo
    return build_authenticated_repo_url(repo, auth.username, auth.password)


def list_remote_refs(
    repo_url: str,
    *,
    username: str | None = None,
    password: str | None = None,
) -> list[GitRef]:
    repo = _validate_repo_url(repo_url)
    auth_url = build_authenticated_repo_url(repo, username, password)
    use_version_sort = False
    ls_remote_cmd = [
        "git",
        "-c",
        "credential.helper=",
        "ls-remote",
        "--sort=-committerdate",
        "--heads",
        "--tags",
        auth_url,
    ]
    try:
        proc = subprocess.run(
            ls_remote_cmd,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            env={**os.environ, **_GIT_ENV},
        )
        if proc.returncode != 0 and "unknown option" in (proc.stderr or "").lower():
            use_version_sort = True
            proc = subprocess.run(
                [
                    "git",
                    "-c",
                    "credential.helper=",
                    "ls-remote",
                    "--heads",
                    "--tags",
                    auth_url,
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
                env={**os.environ, **_GIT_ENV},
            )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail="后端未安装 git，无法查询仓库引用") from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=400, detail="查询 Git 仓库超时，请检查地址与网络") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "git ls-remote 失败").strip()
        if "Authentication failed" in detail or "401" in detail or "403" in detail:
            detail = "Git 认证失败，请检查密钥中心中的账号密码"
        raise HTTPException(status_code=400, detail=detail)

    tags: list[str] = []
    branches: list[str] = []
    seen_tags: set[str] = set()
    seen_branches: set[str] = set()
    for line in (proc.stdout or "").splitlines():
        parts = line.split("\t")
        if len(parts) != 2:
            continue
        ref = parts[1].strip()
        if ref.startswith("refs/heads/"):
            name = ref.removeprefix("refs/heads/")
            if name not in seen_branches:
                seen_branches.add(name)
                branches.append(name)
        elif ref.startswith("refs/tags/"):
            name = ref.removeprefix("refs/tags/")
            if _REF_SUFFIX.search(name):
                continue
            if name not in seen_tags:
                seen_tags.add(name)
                tags.append(name)

    if use_version_sort:
        tags = sort_names_newest_first(tags)
        branches = sort_names_newest_first(branches)

    out: list[GitRef] = [GitRef(name=name, ref_type="tag") for name in tags]
    out.extend(GitRef(name=name, ref_type="branch") for name in branches)
    return out


def render_deploy_script(
    template: str,
    *,
    app_name: str,
    env_name: str,
    ref: str,
    ref_type: str,
    workdir: str,
    repo_url: str,
) -> str:
    tag = ref if ref_type == "tag" else ""
    branch = ref if ref_type == "branch" else ""
    mapping = {
        "{ref}": ref,
        "{tag}": tag,
        "{branch}": branch,
        "{app_name}": app_name,
        "{env_name}": env_name,
        "{workdir}": workdir,
        "{repo_url}": repo_url,
    }
    rendered = template or ""
    for key, value in mapping.items():
        rendered = rendered.replace(key, value)
    return rendered
