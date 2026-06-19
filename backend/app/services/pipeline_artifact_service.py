"""发布制品留存与历史版本查询。"""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import AppEnv, ImageRegistry, PipelineRun, User
from app.services.build_runner_service import (
    BUILD_ROOT,
    detect_artifact_type,
    git_head_sha,
)
from app.services.registry_service import RegistryServiceError, registry_service

ARTIFACT_ROOT = BUILD_ROOT / "artifacts"


def snapshot_workspace(workdir: Path, app_env_id: int, build_number: int) -> Path:
    dest = ARTIFACT_ROOT / str(app_env_id) / str(build_number)
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(
        workdir,
        dest,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"),
        dirs_exist_ok=True,
    )
    return dest


def finalize_docker_run(run: PipelineRun, image: str) -> None:
    run.resolved_image_ref = image
    run.artifact_type = "docker"
    run.artifact_path = image


def finalize_git_run(
    db: Session,
    run: PipelineRun,
    env: AppEnv,
    workdir: Path,
    env_vars: dict[str, str],
) -> None:
    run.git_commit_sha = git_head_sha(workdir)
    publish_mode = getattr(env, "publish_mode", None) or "auto"
    binary_path = getattr(env, "binary_artifact_path", None) or ""
    artifact_type, artifact_hint = detect_artifact_type(workdir, publish_mode, binary_path)
    run.artifact_type = artifact_type

    build_number = int(getattr(run, "build_number", None) or 0)
    if build_number > 0:
        try:
            snap = snapshot_workspace(workdir, run.app_env_id, build_number)
            run.artifact_path = str(snap)
        except Exception:
            run.artifact_path = artifact_hint or str(workdir)
    else:
        run.artifact_path = artifact_hint or str(workdir)

    image_tag = (env_vars.get("IMAGE_TAG") or run.image_tag or "").strip()
    if artifact_type == "docker" and env.registry_id and env.image_repo and image_tag:
        reg = db.query(ImageRegistry).filter(ImageRegistry.id == env.registry_id).first()
        if reg:
            try:
                run.resolved_image_ref = registry_service.docker_image_ref(reg, env.image_repo, image_tag)
            except RegistryServiceError:
                run.resolved_image_ref = image_tag
    elif image_tag:
        run.resolved_image_ref = image_tag


def list_artifact_versions(
    db: Session,
    project_id: int,
    app_env_id: int,
    *,
    limit: int = 50,
) -> list[dict]:
    rows = (
        db.query(PipelineRun, User.username)
        .outerjoin(User, User.id == PipelineRun.triggered_by)
        .filter(
            PipelineRun.project_id == project_id,
            PipelineRun.app_env_id == app_env_id,
            PipelineRun.status == "success",
        )
        .order_by(PipelineRun.id.desc())
        .limit(limit)
        .all()
    )
    latest_id = rows[0][0].id if rows else None
    items: list[dict] = []
    for run, username in rows:
        items.append(
            {
                "run_id": run.id,
                "build_number": getattr(run, "build_number", None),
                "image_tag": run.image_tag,
                "deploy_type": getattr(run, "deploy_type", None) or "docker",
                "git_ref_type": getattr(run, "git_ref_type", None),
                "git_commit_sha": getattr(run, "git_commit_sha", None),
                "resolved_image_ref": getattr(run, "resolved_image_ref", None),
                "artifact_type": getattr(run, "artifact_type", None),
                "artifact_path": getattr(run, "artifact_path", None),
                "created_at": run.created_at,
                "triggered_by_username": username,
                "is_latest_success": run.id == latest_id,
            }
        )
    return items


def build_rollback_run(
    db: Session,
    *,
    project_id: int,
    target: PipelineRun,
    user_id: int,
    next_build_number: int,
) -> PipelineRun:
    deploy_type = (getattr(target, "deploy_type", None) or "docker").strip().lower()
    target_label = f"Build #{target.build_number}" if target.build_number else f"#{target.id}"
    version_label = target.resolved_image_ref or target.image_tag
    run = PipelineRun(
        project_id=project_id,
        app_id=target.app_id,
        app_env_id=target.app_env_id,
        image_tag=target.image_tag,
        deploy_type=deploy_type,
        git_ref_type=getattr(target, "git_ref_type", None) if deploy_type == "git" else None,
        build_number=next_build_number,
        build_id=str(next_build_number) if deploy_type == "git" else None,
        publish_target=getattr(target, "publish_target", None) if deploy_type == "git" else None,
        status="pending",
        trigger_source="rollback",
        triggered_by=user_id,
        rollback_source_run_id=target.id,
        logs=(
            f"回滚到历史版本 {target_label}（发布 #{target.id}）\n"
            f"版本标识: {version_label}\n"
        ),
    )
    db.add(run)
    db.flush()
    return run
