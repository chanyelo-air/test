"""多云镜像仓库统一接入服务。"""

from __future__ import annotations

import json
import re
import shlex
from typing import Any
from urllib.parse import quote

import httpx

from app.core.config import settings
from app.core.crypto import decrypt_secret, encrypt_secret
from app.services.ref_sort import collect_harbor_tags_from_artifacts, sort_names_newest_first
from app.models import ImageRegistry, RegistryProvider


class RegistryServiceError(Exception):
    pass


def _parse_auth(registry: ImageRegistry) -> dict[str, str]:
    raw = decrypt_secret(registry.encrypted_payload)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {"auth_type": "password", "password": raw}
    return {k: str(v) for k, v in data.items()}


def _parse_bearer_challenge(header: str) -> dict[str, str]:
    if not header.lower().startswith("bearer "):
        return {}
    params: dict[str, str] = {}
    for match in re.finditer(r'(\w+)="([^"]*)"', header[7:], re.IGNORECASE):
        params[match.group(1).lower()] = match.group(2)
    return params


def _repo_item(registry: ImageRegistry, image_repo: str) -> dict[str, Any]:
    return {
        "registry_id": registry.id,
        "registry_name": registry.name,
        "provider": registry.provider.value,
        "image_repo": image_repo,
        "registry_url": registry.registry_url.rstrip("/"),
    }


class RegistryService:
    def _registry_host(self, registry: ImageRegistry) -> str:
        base = self._registry_base_url(registry).rstrip("/")
        if base.startswith("https://"):
            return base[8:]
        if base.startswith("http://"):
            return base[7:]
        return base

    def _image_repo_has_registry_host(self, image_repo: str) -> bool:
        path = image_repo.strip().strip("/")
        if not path or "/" not in path:
            return False
        first = path.split("/", 1)[0]
        return "." in first or ":" in first

    def docker_image_ref(
        self,
        registry: ImageRegistry | None,
        image_repo: str,
        tag: str,
    ) -> str:
        path = image_repo.strip().strip("/")
        if not path:
            return tag
        if self._image_repo_has_registry_host(path):
            return f"{path}:{tag}"
        if registry:
            return f"{self._registry_host(registry)}/{path}:{tag}"
        return f"{path}:{tag}"

    def docker_login_command(self, registry: ImageRegistry) -> str:
        auth = _parse_auth(registry)
        user = registry.username or auth.get("username") or ""
        password = auth.get("password") or ""
        if not user or not password:
            raise RegistryServiceError("镜像仓库未配置用户名或密码，无法在目标主机登录")
        host = shlex.quote(self._registry_host(registry))
        user_q = shlex.quote(user)
        pwd_q = shlex.quote(password)
        return f"printf '%s' {pwd_q} | docker login --username={user_q} --password-stdin {host}"

    def docker_login_remote_hosts(
        self,
        db,
        hosts: list,
        registry: ImageRegistry,
    ) -> list[tuple[Any, int, str, str]]:
        """在远程宿主机上登录镜像仓库（Git 远程发布 / Docker 发布共用）。"""
        from app.services.ssh_tunnel import run_remote_docker_login

        user, password = self._registry_auth(registry)
        host = self._registry_host(registry)
        results: list[tuple[Any, int, str, str]] = []
        for target in hosts:
            code, out, err = run_remote_docker_login(
                db,
                target,
                username=user,
                password=password,
                registry_host=host,
            )
            results.append((target, code, out, err))
        return results

    def script_env_vars_public(self, registry: ImageRegistry) -> dict[str, str]:
        host = self._registry_host(registry)
        return {
            "REGISTRY_HOST": host,
            "REGISTRY_URL": (registry.registry_url or "").rstrip("/"),
            "REGISTRY_NAMESPACE": registry.namespace or "",
        }

    def script_env_vars(self, registry: ImageRegistry) -> dict[str, str]:
        user, password = self._registry_auth(registry)
        host = self._registry_host(registry)
        return {
            **self.script_env_vars_public(registry),
            "REGISTRY_USERNAME": user,
            "REGISTRY_PASSWORD": password,
        }

    def script_context_placeholders(self, registry: ImageRegistry) -> dict[str, str]:
        pub = self.script_env_vars_public(registry)
        return {
            "{registry_host}": pub["REGISTRY_HOST"],
            "{registry_url}": pub["REGISTRY_URL"],
            "{registry_namespace}": pub["REGISTRY_NAMESPACE"],
        }

    def search_repositories(
        self, registry: ImageRegistry, keyword: str, limit: int = 30
    ) -> list[dict[str, Any]]:
        keyword = keyword.strip()
        if registry.provider == RegistryProvider.HARBOR:
            return self._search_harbor(registry, keyword, limit)
        if registry.provider == RegistryProvider.ALIYUN:
            return self._search_aliyun(registry, keyword, limit)
        if registry.provider == RegistryProvider.TENCENT:
            return self._search_tencent(registry, keyword, limit)
        raise RegistryServiceError(f"不支持的仓库类型: {registry.provider}")

    def list_tags(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        tags, _ = self._list_tags_with_candidates(registry, image_repo)
        return tags

    def list_tags_any(
        self,
        registries: list[ImageRegistry],
        image_repo: str,
        preferred_registry_id: int | None = None,
    ) -> tuple[list[str], int | None]:
        ordered: list[ImageRegistry] = []
        if preferred_registry_id:
            preferred = next((r for r in registries if r.id == preferred_registry_id), None)
            if preferred:
                ordered.append(preferred)
        for reg in registries:
            if reg.is_active and reg not in ordered:
                ordered.append(reg)
        last_error: RegistryServiceError | None = None
        for reg in ordered:
            try:
                tags, _ = self._list_tags_with_candidates(reg, image_repo)
                if tags:
                    return tags, reg.id
            except RegistryServiceError as exc:
                last_error = exc
        if last_error:
            raise last_error
        return [], preferred_registry_id

    def _image_repo_candidates(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        raw = image_repo.strip().strip("/")
        if not raw:
            return []
        ns = (registry.namespace or "").strip()
        candidates = [raw]
        if ns and "/" not in raw:
            candidates.append(f"{ns}/{raw}")
        return list(dict.fromkeys(candidates))

    def _list_tags_with_candidates(
        self, registry: ImageRegistry, image_repo: str
    ) -> tuple[list[str], str]:
        last_error: RegistryServiceError | None = None
        for candidate in self._image_repo_candidates(registry, image_repo):
            try:
                tags = self._list_tags_for_provider(registry, candidate)
                if tags:
                    return tags, candidate
            except RegistryServiceError as exc:
                last_error = exc
        if last_error:
            raise last_error
        return [], image_repo

    def _list_tags_for_provider(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        if registry.provider == RegistryProvider.HARBOR:
            return self._list_harbor_tags(registry, image_repo)
        if registry.provider == RegistryProvider.ALIYUN:
            return self._list_aliyun_tags(registry, image_repo)
        if registry.provider == RegistryProvider.TENCENT:
            return self._list_tencent_tags(registry, image_repo)
        raise RegistryServiceError(f"不支持的仓库类型: {registry.provider}")

    def test_connection(self, registry: ImageRegistry) -> None:
        if registry.provider == RegistryProvider.GIT:
            return
        if registry.provider in {RegistryProvider.ALIYUN, RegistryProvider.TENCENT}:
            self._verify_registry_v2_login(registry)
            return
        self.search_repositories(registry, "a", limit=1)

    def search_all(self, registries: list[ImageRegistry], keyword: str, limit: int = 30) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for reg in registries:
            if not reg.is_active or reg.provider == RegistryProvider.GIT:
                continue
            try:
                items = self.search_repositories(reg, keyword, limit=limit)
                results.extend(items)
                if len(results) >= limit:
                    break
            except Exception:
                continue
        return results[:limit]

    def _registry_base_url(self, registry: ImageRegistry) -> str:
        url = registry.registry_url.rstrip("/")
        if not url.startswith("http"):
            url = f"https://{url}"
        return url

    def _registry_auth(self, registry: ImageRegistry) -> tuple[str, str]:
        auth = _parse_auth(registry)
        if auth.get("auth_type") == "aksk":
            user = auth.get("access_key", registry.username or "")
            password = auth.get("secret_key", "")
        else:
            user = registry.username or ""
            password = auth.get("password", "")
        if not user or not password:
            raise RegistryServiceError("请配置用户名和密码")
        return user, password

    def _harbor_auth(self, registry: ImageRegistry) -> tuple[str, str]:
        return self._registry_auth(registry)

    def _registry_v2_scope_for_path(self, path: str) -> str:
        if "_catalog" in path:
            return "registry:catalog:*"
        match = re.match(r"^/v2/(.+)/tags/list$", path)
        if match:
            return f"repository:{match.group(1)}:pull"
        return ""

    def _verify_registry_v2_login(self, registry: ImageRegistry) -> None:
        user, password = self._registry_auth(registry)
        base = self._registry_base_url(registry)
        with httpx.Client(verify=registry.verify_ssl, timeout=15.0) as client:
            resp = client.get(f"{base}/v2/")
            if resp.status_code != 401:
                resp.raise_for_status()
                return
            challenge = _parse_bearer_challenge(resp.headers.get("WWW-Authenticate", ""))
            realm = challenge.get("realm", "")
            if not realm:
                raise RegistryServiceError("镜像仓库未返回认证地址，请检查仓库地址")
            params: dict[str, str] = {}
            service = challenge.get("service", "")
            if service:
                params["service"] = service
            scope = challenge.get("scope", "")
            if scope:
                params["scope"] = scope
            token_resp = client.get(realm, params=params, auth=(user, password))
            if token_resp.status_code == 401:
                raise RegistryServiceError("镜像仓库认证失败，请检查用户名和密码")
            token_resp.raise_for_status()

    def _registry_v2_fetch_token(
        self,
        client: httpx.Client,
        registry: ImageRegistry,
        challenge: dict[str, str],
        user: str,
        password: str,
        fallback_scope: str,
    ) -> str:
        realm = challenge.get("realm", "")
        if not realm:
            raise RegistryServiceError("镜像仓库未返回认证地址，请检查仓库地址")
        service = challenge.get("service", "")
        scope = challenge.get("scope") or fallback_scope
        params: dict[str, str] = {}
        if service:
            params["service"] = service
        if scope:
            params["scope"] = scope
        token_resp = client.get(realm, params=params, auth=(user, password))
        if token_resp.status_code == 401:
            raise RegistryServiceError("镜像仓库认证失败，请检查用户名和密码")
        token_resp.raise_for_status()
        data = token_resp.json()
        token = data.get("token") or data.get("access_token")
        if not token:
            raise RegistryServiceError("镜像仓库认证失败，无法获取访问令牌")
        return str(token)

    def _registry_v2_get(
        self,
        registry: ImageRegistry,
        path: str,
        params: dict[str, str | int] | None = None,
    ) -> httpx.Response:
        base = self._registry_base_url(registry)
        user, password = self._registry_auth(registry)
        url = f"{base}{path}"
        fallback_scope = self._registry_v2_scope_for_path(path)
        with httpx.Client(verify=registry.verify_ssl, timeout=15.0) as client:
            resp = client.get(url, params=params)
            if resp.status_code == 401:
                challenge = _parse_bearer_challenge(resp.headers.get("WWW-Authenticate", ""))
                if challenge:
                    token = self._registry_v2_fetch_token(
                        client, registry, challenge, user, password, fallback_scope
                    )
                    resp = client.get(
                        url,
                        params=params,
                        headers={"Authorization": f"Bearer {token}"},
                    )
                else:
                    resp = client.get(url, params=params, auth=(user, password))
            resp.raise_for_status()
            return resp

    def _registry_v2_repo_exists(self, registry: ImageRegistry, image_repo: str) -> bool:
        encoded = quote(image_repo.strip().strip("/"), safe="/")
        try:
            resp = self._registry_v2_get(registry, f"/v2/{encoded}/tags/list")
            return resp.status_code == 200
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {404, 405}:
                return False
            if exc.response.status_code == 401:
                raise RegistryServiceError("镜像仓库认证失败，请检查用户名和密码") from exc
            raise RegistryServiceError(f"查询镜像仓库失败: {exc}") from exc

    def _search_registry_v2_catalog(
        self, registry: ImageRegistry, keyword: str, limit: int
    ) -> list[dict[str, Any]]:
        repos: list[str] = []
        last: str | None = None
        while len(repos) < 2000:
            params: dict[str, str | int] = {"n": 100}
            if last:
                params["last"] = last
            resp = self._registry_v2_get(registry, "/v2/_catalog", params=params)
            batch = resp.json().get("repositories") or []
            if not batch:
                break
            repos.extend(batch)
            if len(batch) < 100:
                break
            last = batch[-1]
        return self._filter_registry_v2_repos(registry, repos, keyword, limit)

    def _search_registry_v2_by_name(
        self, registry: ImageRegistry, keyword: str, limit: int
    ) -> list[dict[str, Any]]:
        keyword = keyword.strip()
        ns = (registry.namespace or "").strip()
        candidates: list[str] = []
        if "/" in keyword:
            path = keyword.strip("/")
            candidates.append(path)
            if ns and not path.startswith(f"{ns}/"):
                candidates.append(f"{ns}/{path.split('/')[-1]}")
        elif ns:
            candidates.append(f"{ns}/{keyword}")
        else:
            raise RegistryServiceError("该镜像仓库不支持全量列表，请配置命名空间后按镜像名搜索")
        seen: set[str] = set()
        results: list[dict[str, Any]] = []
        for image_repo in candidates:
            if image_repo in seen:
                continue
            seen.add(image_repo)
            verified = self._registry_v2_repo_exists(registry, image_repo)
            if verified or self._should_suggest_cloud_repo(registry, image_repo):
                results.append(_repo_item(registry, image_repo))
            if len(results) >= limit:
                break
        return results

    def _should_suggest_cloud_repo(self, registry: ImageRegistry, image_repo: str) -> bool:
        if registry.provider not in {RegistryProvider.ALIYUN, RegistryProvider.TENCENT}:
            return False
        path = image_repo.strip().strip("/")
        if not path or "/" not in path:
            return False
        ns = (registry.namespace or "").strip()
        if not ns or not path.startswith(f"{ns}/"):
            return False
        repo_name = path.split("/", 1)[1]
        if not repo_name or "/" in repo_name:
            return False
        return bool(re.fullmatch(r"[a-z0-9][a-z0-9._-]*", repo_name, re.IGNORECASE))

    def _search_cloud_registry_v2(
        self, registry: ImageRegistry, keyword: str, limit: int
    ) -> list[dict[str, Any]]:
        keyword = keyword.strip()
        if not keyword:
            return []
        try:
            results = self._search_registry_v2_catalog(registry, keyword, limit)
            if results:
                return results
        except httpx.HTTPStatusError:
            pass
        return self._search_registry_v2_by_name(registry, keyword, limit)

    def _filter_registry_v2_repos(
        self, registry: ImageRegistry, repos: list[str], keyword: str, limit: int
    ) -> list[dict[str, Any]]:
        kw = keyword.lower()
        ns_filter = (registry.namespace or "").strip()
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        for repo in repos:
            if ns_filter and not repo.startswith(f"{ns_filter}/"):
                continue
            if kw not in repo.lower():
                continue
            if repo in seen:
                continue
            seen.add(repo)
            results.append(_repo_item(registry, repo))
            if len(results) >= limit:
                break
        return results

    def _search_registry_v2(self, registry: ImageRegistry, keyword: str, limit: int) -> list[dict[str, Any]]:
        if not keyword:
            return []
        try:
            return self._search_registry_v2_catalog(registry, keyword, limit)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in {403, 404, 405}:
                return self._search_registry_v2_by_name(registry, keyword, limit)
            if exc.response.status_code == 401:
                raise RegistryServiceError("镜像仓库认证失败，请检查用户名和密码") from exc
            raise RegistryServiceError(f"查询镜像仓库失败: {exc}") from exc

    def _list_registry_v2_tags(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        encoded = quote(image_repo.strip().strip("/"), safe="/")
        path = f"/v2/{encoded}/tags/list"
        tags: list[str] = []
        last: str | None = None
        while True:
            params: dict[str, str | int] = {"n": 100}
            if last:
                params["last"] = last
            try:
                resp = self._registry_v2_get(registry, path, params=params)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 401:
                    raise RegistryServiceError("镜像仓库认证失败，请检查用户名和密码") from exc
                if exc.response.status_code in {404, 405}:
                    return []
                raise RegistryServiceError(f"查询镜像 Tag 失败: {exc}") from exc
            batch = resp.json().get("tags") or []
            if batch:
                tags.extend(str(t) for t in batch if t)
            if not batch or len(batch) < 100:
                break
            last = batch[-1]
        return sorted(set(tags), reverse=True)

    def _resolve_image_repo(self, registry: ImageRegistry, image_repo: str) -> str:
        path = image_repo.strip().strip("/")
        ns = (registry.namespace or "").strip()
        if ns and "/" not in path:
            return f"{ns}/{path}"
        return path

    def _search_harbor(self, registry: ImageRegistry, keyword: str, limit: int) -> list[dict[str, Any]]:
        if not keyword:
            return []
        base = registry.registry_url.rstrip("/")
        url = f"{base}/api/v2.0/search"
        user, password = self._harbor_auth(registry)
        ns_filter = (registry.namespace or "").strip()
        with httpx.Client(verify=registry.verify_ssl, timeout=15.0) as client:
            resp = client.get(url, auth=(user, password), params={"q": keyword})
            resp.raise_for_status()
            data = resp.json()
        results: list[dict[str, Any]] = []
        seen: set[str] = set()
        kw = keyword.lower()
        for item in data.get("repository") or []:
            project = item.get("project_name") or ""
            name = item.get("repository_name") or ""
            if not project or not name:
                continue
            if ns_filter and project != ns_filter:
                continue
            image_repo = f"{project}/{name}"
            if kw not in image_repo.lower():
                continue
            if image_repo in seen:
                continue
            seen.add(image_repo)
            results.append(_repo_item(registry, image_repo))
            if len(results) >= limit:
                break
        return results

    def _parse_harbor_repo(self, image_repo: str) -> tuple[str, str]:
        path = image_repo.strip().strip("/")
        if "/" not in path:
            raise RegistryServiceError("Harbor 镜像格式应为 project/repository")
        project, repo = path.split("/", 1)
        return project, repo

    def _list_harbor_tags(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        image_repo = self._resolve_image_repo(registry, image_repo)
        project, repo = self._parse_harbor_repo(image_repo)
        base = registry.registry_url.rstrip("/")
        encoded_repo = quote(repo, safe="")
        url = f"{base}/api/v2.0/projects/{project}/repositories/{encoded_repo}/artifacts"
        user, password = self._harbor_auth(registry)
        artifacts: list = []
        page = 1
        with httpx.Client(verify=registry.verify_ssl, timeout=15.0) as client:
            while True:
                resp = client.get(
                    url,
                    auth=(user, password),
                    params={"page": page, "page_size": 50, "with_tag": True, "sort": "-push_time"},
                )
                resp.raise_for_status()
                batch = resp.json()
                if not batch:
                    break
                artifacts.extend(batch)
                if len(batch) < 50:
                    break
                page += 1
        return collect_harbor_tags_from_artifacts(artifacts)

    def _aliyun_client(self, registry: ImageRegistry):
        try:
            from alibabacloud_cr20181201.client import Client as CrClient
            from alibabacloud_tea_openapi import models as open_api_models
        except ImportError as exc:
            raise RegistryServiceError("缺少阿里云 CR SDK") from exc
        auth = _parse_auth(registry)
        if not registry.region:
            raise RegistryServiceError("阿里云仓库需配置 region")
        if not registry.instance_id:
            raise RegistryServiceError("阿里云仓库需配置实例 ID")
        ak = auth.get("access_key") or registry.username or ""
        sk = auth.get("secret_key") or auth.get("password", "")
        config = open_api_models.Config(access_key_id=ak, access_key_secret=sk)
        config.endpoint = f"cr.{registry.region}.aliyuncs.com"
        return CrClient(config)

    def _search_aliyun(self, registry: ImageRegistry, keyword: str, limit: int) -> list[dict[str, Any]]:
        auth = _parse_auth(registry)
        if auth.get("auth_type") != "aksk":
            return self._search_cloud_registry_v2(registry, keyword, limit)
        from alibabacloud_cr20181201 import models as cr_models

        client = self._aliyun_client(registry)
        results: list[dict[str, Any]] = []
        page = 1
        while len(results) < limit:
            req = cr_models.ListRepositoryRequest(
                instance_id=registry.instance_id,
                repo_name=keyword or None,
                page_no=page,
                page_size=min(50, limit),
            )
            resp = client.list_repository(req)
            repos = resp.body.repositories or []
            if not repos:
                break
            for repo in repos:
                ns = repo.repo_namespace or registry.namespace or ""
                name = repo.repo_name or ""
                if not ns or not name:
                    continue
                image_repo = f"{ns}/{name}"
                if keyword and keyword.lower() not in image_repo.lower():
                    continue
                results.append(_repo_item(registry, image_repo))
                if len(results) >= limit:
                    break
            if len(repos) < 50:
                break
            page += 1
        return results

    def _parse_ns_repo(self, image_repo: str) -> tuple[str, str]:
        path = image_repo.strip().strip("/")
        if "/" not in path:
            raise RegistryServiceError("镜像格式应为 namespace/repository")
        ns, name = path.split("/", 1)
        return ns, name

    def _list_aliyun_tags(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        auth = _parse_auth(registry)
        if auth.get("auth_type") != "aksk":
            return self._list_registry_v2_tags(registry, image_repo)
        from alibabacloud_cr20181201 import models as cr_models

        client = self._aliyun_client(registry)
        ns, name = self._parse_ns_repo(image_repo)
        list_req = cr_models.ListRepositoryRequest(
            instance_id=registry.instance_id,
            repo_namespace=ns,
            repo_name=name,
            page_no=1,
            page_size=1,
        )
        list_resp = client.list_repository(list_req)
        repos = list_resp.body.repositories or []
        if not repos:
            return []
        repo_id = repos[0].repo_id
        tag_req = cr_models.ListRepoTagRequest(instance_id=registry.instance_id, repo_id=repo_id)
        tag_resp = client.list_repo_tag(tag_req)
        tags = [t.tag for t in (tag_resp.body.images or []) if t.tag]
        return sort_names_newest_first(list(dict.fromkeys(tags)))

    def _tencent_client(self, registry: ImageRegistry):
        try:
            from tencentcloud.common import credential
            from tencentcloud.common.profile.client_profile import ClientProfile
            from tencentcloud.common.profile.http_profile import HttpProfile
            from tencentcloud.tcr.v20190924 import tcr_client
        except ImportError as exc:
            raise RegistryServiceError("缺少腾讯云 SDK") from exc
        auth = _parse_auth(registry)
        if not registry.region:
            raise RegistryServiceError("腾讯云仓库需配置 region")
        if not registry.instance_id:
            raise RegistryServiceError("腾讯云仓库需配置实例 ID")
        ak = auth.get("access_key") or registry.username or ""
        sk = auth.get("secret_key") or auth.get("password", "")
        cred = credential.Credential(ak, sk)
        http_profile = HttpProfile(endpoint="tcr.tencentcloudapi.com")
        client_profile = ClientProfile(httpProfile=http_profile)
        return tcr_client.TcrClient(cred, registry.region, client_profile)

    def _search_tencent(self, registry: ImageRegistry, keyword: str, limit: int) -> list[dict[str, Any]]:
        auth = _parse_auth(registry)
        if auth.get("auth_type") != "aksk":
            return self._search_cloud_registry_v2(registry, keyword, limit)
        from tencentcloud.tcr.v20190924 import models

        client = self._tencent_client(registry)
        results: list[dict[str, Any]] = []
        offset = 0
        batch = 50
        while len(results) < limit:
            req = models.DescribeRepositoriesRequest()
            req.RegistryId = registry.instance_id
            req.Limit = batch
            req.Offset = offset
            resp = client.DescribeRepositories(req)
            repos = resp.RepositoryList or []
            if not repos:
                break
            for repo in repos:
                ns = repo.Namespace or ""
                name = repo.Name or ""
                if not ns or not name:
                    continue
                image_repo = f"{ns}/{name}"
                if keyword and keyword.lower() not in image_repo.lower():
                    continue
                results.append(_repo_item(registry, image_repo))
                if len(results) >= limit:
                    break
            if len(repos) < batch:
                break
            offset += batch
        return results

    def _list_tencent_tags(self, registry: ImageRegistry, image_repo: str) -> list[str]:
        auth = _parse_auth(registry)
        if auth.get("auth_type") != "aksk":
            return self._list_registry_v2_tags(registry, image_repo)
        from tencentcloud.tcr.v20190924 import models

        client = self._tencent_client(registry)
        ns, name = self._parse_ns_repo(image_repo)
        req = models.DescribeImageManifestsRequest()
        req.RegistryId = registry.instance_id
        req.NamespaceName = ns
        req.RepositoryName = name
        req.Limit = 100
        resp = client.DescribeImageManifests(req)
        tags = [m.ImageVersion for m in (resp.ManifestList or []) if m.ImageVersion]
        return sort_names_newest_first(list(dict.fromkeys(tags)))

    def legacy_harbor_search(self, keyword: str, limit: int = 30) -> list[dict[str, Any]]:
        if not settings.harbor_enabled:
            return []
        reg = ImageRegistry(
            id=0,
            name="环境变量 Harbor",
            provider=RegistryProvider.HARBOR,
            registry_url=settings.harbor_url,
            username=settings.harbor_username,
            encrypted_payload=encrypt_secret(settings.harbor_password),
            verify_ssl=settings.harbor_verify_ssl,
            is_active=True,
        )
        return self._search_harbor(reg, keyword, limit)


registry_service = RegistryService()
