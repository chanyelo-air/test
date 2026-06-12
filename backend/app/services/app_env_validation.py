"""任务环境配置保存时的 Shell 安全校验。"""

from __future__ import annotations

from app.core.shell_safety import (
    ShellSafetyError,
    assert_docker_image_ref,
    assert_git_repo_url,
    assert_image_repo_path,
    assert_path_literal,
    validate_user_pipeline_script,
)


def validate_app_env_fields(
    *,
    deploy_type: str,
    build_script: str | None = None,
    deploy_script: str | None = None,
    build_container_image: str | None = None,
    git_workdir: str | None = None,
    git_repo_url: str | None = None,
    image_repo: str | None = None,
) -> None:
    dt = (deploy_type or "docker").strip().lower()
    if dt == "git":
        validate_user_pipeline_script(build_script, label="编译/发布脚本")
        if deploy_script:
            validate_user_pipeline_script(deploy_script, label="部署脚本")
    container_image = (build_container_image or "").strip()
    if container_image:
        assert_docker_image_ref(container_image)
    workdir = (git_workdir or "").strip()
    if workdir:
        assert_path_literal(workdir, label="Git 工作目录")
    repo_url = (git_repo_url or "").strip()
    if repo_url:
        assert_git_repo_url(repo_url)
    repo_path = (image_repo or "").strip()
    if repo_path:
        assert_image_repo_path(repo_path)


def shell_safety_http_detail(exc: ShellSafetyError) -> str:
    return str(exc)
