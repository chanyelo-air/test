from urllib.parse import quote

import httpx

from app.core.config import settings


class HarborService:
    def _parse_repo(self, image_repo: str) -> tuple[str, str]:
        path = image_repo.strip().strip("/")
        base = settings.harbor_url.rstrip("/")
        if base and path.startswith(base):
            path = path[len(base) :].lstrip("/")
        if "/" in path:
            project, repo = path.split("/", 1)
            return project, repo
        raise ValueError("镜像仓库格式应为 project/repository，例如: library/nginx")

    def list_tags(self, image_repo: str) -> list[str]:
        if not settings.harbor_enabled:
            return []
        project, repo = self._parse_repo(image_repo)
        base = settings.harbor_url.rstrip("/")
        encoded_repo = quote(repo, safe="")
        url = f"{base}/api/v2.0/projects/{project}/repositories/{encoded_repo}/artifacts"
        auth = (settings.harbor_username, settings.harbor_password)
        tags: list[str] = []
        page = 1
        with httpx.Client(verify=settings.harbor_verify_ssl, timeout=15.0) as client:
            while True:
                resp = client.get(url, auth=auth, params={"page": page, "page_size": 50, "with_tag": True})
                resp.raise_for_status()
                artifacts = resp.json()
                if not artifacts:
                    break
                for artifact in artifacts:
                    for tag_obj in artifact.get("tags") or []:
                        name = tag_obj.get("name")
                        if name and name not in tags:
                            tags.append(name)
                if len(artifacts) < 50:
                    break
                page += 1
        return sorted(tags, reverse=True)

    def search_repositories(self, keyword: str, limit: int = 30) -> list[dict[str, str]]:
        if not settings.harbor_enabled:
            return []
        keyword = keyword.strip()
        if not keyword:
            return []
        base = settings.harbor_url.rstrip("/")
        url = f"{base}/api/v2.0/search"
        auth = (settings.harbor_username, settings.harbor_password)
        with httpx.Client(verify=settings.harbor_verify_ssl, timeout=15.0) as client:
            resp = client.get(url, auth=auth, params={"q": keyword})
            resp.raise_for_status()
            data = resp.json()
        results: list[dict[str, str]] = []
        seen: set[str] = set()
        for item in data.get("repository") or []:
            project = item.get("project_name") or ""
            name = item.get("repository_name") or ""
            if not project or not name:
                continue
            image_repo = f"{project}/{name}"
            if image_repo in seen:
                continue
            seen.add(image_repo)
            results.append({"image_repo": image_repo, "project": project, "name": name})
            if len(results) >= limit:
                break
        return results


harbor_service = HarborService()
