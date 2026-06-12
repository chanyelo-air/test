from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import App, AppEnv, AppEnvHost, AppEnvNode, CmdbNode, Credential, CredentialType, Host, ImageRegistry, PipelineRun, Project, ProjectMember, RegistryProvider, User
from app.services.env_definitions_service import validate_env_code
from app.services.audit_service import client_ip, record_audit
from app.schemas import (
    AppCopyBody,
    AppCopyItemOut,
    AppCopyOut,
    AppCreate,
    AppEnvCopyBody,
    AppEnvCopyItemOut,
    AppEnvCopyOut,
    AppEnvCreate,
    AppEnvOut,
    AppEnvUpdate,
    AppOut,
    AppUpdate,
    AppWithEnvsOut,
    MessageOut,
    ProjectCreate,
    ProjectMemberCreate,
    ProjectOut,
    ProjectUpdate,
)
from app.services.auth_engine import auth_engine
from app.services.app_env_service import count_env_hosts, resolve_env_hosts
from app.core.shell_safety import ShellSafetyError, assert_docker_container_name
from app.services.app_env_validation import shell_safety_http_detail, validate_app_env_fields

router = APIRouter(prefix="/projects", tags=["项目空间"])


def _audit_project(
    db: Session,
    actor: User,
    request: Request | None,
    action: str,
    *,
    project_id: int | None = None,
    resource_type: str,
    resource_id: str | int | None = None,
    detail: dict | None = None,
) -> None:
    record_audit(
        db,
        user_id=actor.id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        project_id=project_id,
        detail=detail,
        ip_address=client_ip(request),
        actor_username=actor.username,
        commit=False,
    )


def _unique_app_name(db: Session, project_id: int, base_name: str) -> str:
    if not db.query(App).filter(App.project_id == project_id, App.name == base_name).first():
        return base_name
    idx = 1
    while True:
        candidate = f"{base_name}_copy{idx if idx > 1 else ''}"
        if not db.query(App).filter(App.project_id == project_id, App.name == candidate).first():
            return candidate
        idx += 1


def _set_env_bindings(db: Session, env_id: int, host_ids: list[int], node_ids: list[int]) -> None:
    db.query(AppEnvHost).filter(AppEnvHost.app_env_id == env_id).delete()
    db.query(AppEnvNode).filter(AppEnvNode.app_env_id == env_id).delete()
    for hid in host_ids:
        db.add(AppEnvHost(app_env_id=env_id, host_id=hid))
    for nid in node_ids:
        db.add(AppEnvNode(app_env_id=env_id, node_id=nid))


def _normalize_git_env_bindings(deploy_type: str, publish_target: str | None, host_ids: list[int], node_ids: list[int]):
    if deploy_type != "git":
        return host_ids, node_ids
    target = (publish_target or "remote").strip().lower()
    if target == "local":
        return [], []
    return host_ids, node_ids


def _validate_env_bindings(deploy_type: str, publish_target: str | None, host_ids: list[int], node_ids: list[int]) -> None:
    if deploy_type == "git" and (publish_target or "remote").strip().lower() == "local":
        return
    if not host_ids and not node_ids:
        raise HTTPException(status_code=400, detail="请绑定 CMDB 子目录或宿主机")


def _clear_git_runtime_settings(env: AppEnv) -> None:
    """Git 任务不在平台侧安装语言运行时，忽略历史 build_language 配置。"""
    env.build_language = "none"
    env.build_language_version = None
    env.auto_install_runtime = False


def _validate_git_registry(db: Session, registry_id: int | None) -> None:
    if registry_id is None:
        return
    reg = db.query(ImageRegistry).filter(ImageRegistry.id == registry_id).first()
    if not reg:
        raise HTTPException(status_code=400, detail="Git 凭证不存在")
    if reg.provider != RegistryProvider.GIT:
        raise HTTPException(status_code=400, detail="请选择 Git 账号密码类型的仓库密钥")


def _validate_app_name(name: str) -> None:
    try:
        assert_docker_container_name(name.strip())
    except ShellSafetyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _validate_app_env_payload(
    deploy_type: str,
    *,
    build_script: str | None = None,
    deploy_script: str | None = None,
    build_container_image: str | None = None,
    git_workdir: str | None = None,
    git_repo_url: str | None = None,
    image_repo: str | None = None,
) -> None:
    try:
        validate_app_env_fields(
            deploy_type=deploy_type,
            build_script=build_script,
            deploy_script=deploy_script,
            build_container_image=build_container_image,
            git_workdir=git_workdir,
            git_repo_url=git_repo_url,
            image_repo=image_repo,
        )
    except ShellSafetyError as exc:
        raise HTTPException(status_code=400, detail=shell_safety_http_detail(exc)) from exc


_GIT_ENV_FIELDS = (
    "git_repo_url",
    "git_registry_id",
    "git_workdir",
    "git_ref_mode",
    "git_ref_filter",
    "image_tag_filter",
    "build_language",
    "build_language_version",
    "auto_install_runtime",
    "build_container_image",
    "build_script",
    "publish_target",
    "publish_mode",
    "approval_required",
    "binary_artifact_path",
    "deploy_script",
)


def _duplicate_app_env(db: Session, source: AppEnv, *, app_id: int, env_name: str) -> AppEnv:
    validated_name = validate_env_code(db, env_name)
    if db.query(AppEnv).filter(AppEnv.app_id == app_id, AppEnv.env_name == validated_name).first():
        raise HTTPException(status_code=400, detail=f"该应用下已存在环境「{validated_name}」")
    new_env = AppEnv(
        app_id=app_id,
        env_name=validated_name,
        deploy_type=source.deploy_type,
        registry_id=source.registry_id,
        image_repo=source.image_repo,
        git_repo_url=source.git_repo_url,
        git_registry_id=getattr(source, "git_registry_id", None),
        git_workdir=source.git_workdir,
        git_ref_mode=getattr(source, "git_ref_mode", "both"),
        git_ref_filter=getattr(source, "git_ref_filter", None),
        image_tag_filter=getattr(source, "image_tag_filter", None),
        build_language=getattr(source, "build_language", None),
        build_language_version=getattr(source, "build_language_version", None),
        auto_install_runtime=getattr(source, "auto_install_runtime", True),
        build_container_image=getattr(source, "build_container_image", None),
        build_script=getattr(source, "build_script", None),
        publish_target=getattr(source, "publish_target", "remote"),
        publish_mode=getattr(source, "publish_mode", "auto"),
        approval_required=bool(getattr(source, "approval_required", False)),
        binary_artifact_path=getattr(source, "binary_artifact_path", None),
        deploy_script=source.deploy_script,
        container_port=source.container_port,
        health_check_url=source.health_check_url,
        port_mappings=source.port_mappings,
        network_mode=source.network_mode,
        container_args=source.container_args,
        env_vars=source.env_vars,
        volumes=source.volumes,
    )
    db.add(new_env)
    db.flush()
    host_ids = [h.host_id for h in db.query(AppEnvHost).filter_by(app_env_id=source.id).all()]
    node_ids = [n.node_id for n in db.query(AppEnvNode).filter_by(app_env_id=source.id).all()]
    _set_env_bindings(db, new_env.id, host_ids, node_ids)
    return new_env


def _get_or_create_app_for_env_copy(db: Session, target_project: Project, source_app: App) -> App:
    existing = db.query(App).filter(App.project_id == target_project.id, App.name == source_app.name).first()
    if existing:
        return existing
    app = App(
        project_id=target_project.id,
        name=source_app.name,
        description=source_app.description,
    )
    db.add(app)
    db.flush()
    return app


def _copy_app_to_project(db: Session, source_app: App, target_project: Project) -> App:
    new_name = _unique_app_name(db, target_project.id, source_app.name)
    copied = App(
        project_id=target_project.id,
        name=new_name,
        description=source_app.description,
    )
    db.add(copied)
    db.flush()
    for env in db.query(AppEnv).filter(AppEnv.app_id == source_app.id).all():
        _duplicate_app_env(db, env, app_id=copied.id, env_name=env.env_name)
    return copied


def _require_project_member(db: Session, user: User, project_id: int) -> None:
    if not auth_engine.is_project_member(db, user, project_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="非项目成员")


@router.get("", response_model=list[ProjectOut])
def list_projects(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.is_superuser:
        return db.query(Project).order_by(Project.id.desc()).all()
    project_ids = auth_engine.accessible_project_ids(db, user) or set()
    if not project_ids:
        return []
    return db.query(Project).filter(Project.id.in_(project_ids)).order_by(Project.id.desc()).all()


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    body: ProjectCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings:manage")),
):
    if db.query(Project).filter((Project.name == body.name) | (Project.code == body.code)).first():
        raise HTTPException(status_code=400, detail="项目名或编码已存在")
    project = Project(name=body.name, code=body.code, description=body.description)
    db.add(project)
    db.flush()
    from app.services.project_scope import ensure_project_root_node

    ensure_project_root_node(db, project)
    _audit_project(
        db,
        actor,
        request,
        "project:create",
        project_id=project.id,
        resource_type="project",
        resource_id=project.id,
        detail={"name": project.name, "code": project.code},
    )
    db.commit()
    db.refresh(project)
    return project


@router.put("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: int,
    body: ProjectUpdate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings:manage")),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="项目不存在")
    changes = sorted(body.model_dump(exclude_unset=True).keys())
    if body.name is not None:
        project.name = body.name
    if body.description is not None:
        project.description = body.description
    if body.is_active is not None:
        project.is_active = body.is_active
    if changes:
        _audit_project(
            db,
            actor,
            request,
            "project:update",
            project_id=project_id,
            resource_type="project",
            resource_id=project_id,
            detail={"name": project.name, "code": project.code, "changes": changes},
        )
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{project_id}", response_model=MessageOut)
def delete_project(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings:manage")),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="目录不存在")
    if project.code == "default":
        raise HTTPException(status_code=400, detail="主目录不可删除")
    _audit_project(
        db,
        actor,
        request,
        "project:delete",
        project_id=project_id,
        resource_type="project",
        resource_id=project_id,
        detail={"name": project.name, "code": project.code},
    )
    db.delete(project)
    db.commit()
    return MessageOut(message="删除成功")


@router.post("/{project_id}/members", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def add_member(
    project_id: int,
    body: ProjectMemberCreate,
    request: Request,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("settings:manage")),
):
    if not db.query(Project).filter(Project.id == project_id).first():
        raise HTTPException(status_code=404, detail="项目不存在")
    exists = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == body.user_id)
        .first()
    )
    if exists:
        raise HTTPException(status_code=400, detail="用户已在项目中")
    db.add(ProjectMember(project_id=project_id, user_id=body.user_id, role=body.role))
    _audit_project(
        db,
        actor,
        request,
        "project:member_add",
        project_id=project_id,
        resource_type="project_member",
        resource_id=body.user_id,
        detail={"user_id": body.user_id, "role": body.role},
    )
    db.commit()
    return MessageOut(message="添加成功")


@router.get("/{project_id}/apps", response_model=list[AppOut])
def list_apps(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:view")),
):
    _require_project_member(db, user, project_id)
    apps = db.query(App).filter(App.project_id == project_id).order_by(App.id.desc()).all()
    if user.is_superuser:
        return apps
    return [a for a in apps if auth_engine.has_app_scope(db, user, a.id)]


@router.post("/{project_id}/apps", response_model=AppOut, status_code=status.HTTP_201_CREATED)
def create_app(
    project_id: int,
    body: AppCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
    x_project_id: str | None = Header(default=None, alias="X-Project-Id"),
):
    _require_project_member(db, user, project_id)
    _validate_app_name(body.name)
    app = App(
        project_id=project_id,
        name=body.name,
        description=body.description,
    )
    db.add(app)
    db.flush()
    _audit_project(
        db,
        user,
        request,
        "app:create",
        project_id=project_id,
        resource_type="app",
        resource_id=app.id,
        detail={"name": app.name},
    )
    db.commit()
    db.refresh(app)
    return app


@router.put("/{project_id}/apps/{app_id}", response_model=AppOut)
def update_app(
    project_id: int,
    app_id: int,
    body: AppUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    changes = sorted(body.model_dump(exclude_unset=True).keys())
    if body.name is not None:
        _validate_app_name(body.name)
        app.name = body.name
    if body.description is not None:
        app.description = body.description
    if changes:
        _audit_project(
            db,
            user,
            request,
            "app:update",
            project_id=project_id,
            resource_type="app",
            resource_id=app_id,
            detail={"name": app.name, "changes": changes},
        )
    db.commit()
    db.refresh(app)
    return app


@router.delete("/{project_id}/apps/{app_id}", response_model=MessageOut)
def delete_app(
    project_id: int,
    app_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    _audit_project(
        db,
        user,
        request,
        "app:delete",
        project_id=project_id,
        resource_type="app",
        resource_id=app_id,
        detail={"name": app.name},
    )
    db.delete(app)
    db.commit()
    return MessageOut(message="删除成功")


@router.post("/{project_id}/apps/{app_id}/copy", response_model=AppCopyOut)
def copy_app(
    project_id: int,
    app_id: int,
    body: AppCopyBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    source = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not source:
        raise HTTPException(status_code=404, detail="应用不存在")
    if not body.target_project_ids:
        raise HTTPException(status_code=400, detail="请选择目标目录")

    items: list[AppCopyItemOut] = []
    for target_id in dict.fromkeys(body.target_project_ids):
        if target_id == project_id:
            continue
        target = db.query(Project).filter(Project.id == target_id, Project.is_active.is_(True)).first()
        if not target:
            raise HTTPException(status_code=404, detail=f"目标目录 {target_id} 不存在或已停用")
        if not auth_engine.is_project_member(db, user, target_id):
            raise HTTPException(status_code=403, detail=f"非目录「{target.name}」成员，无法复制")
        copied = _copy_app_to_project(db, source, target)
        items.append(
            AppCopyItemOut(
                project_id=target.id,
                project_name=target.name,
                app_id=copied.id,
                app_name=copied.name,
            )
        )
    if not items:
        raise HTTPException(status_code=400, detail="未选择有效的目标目录")
    _audit_project(
        db,
        user,
        request,
        "app:copy",
        project_id=project_id,
        resource_type="app",
        resource_id=source.id,
        detail={
            "source_name": source.name,
            "target_project_ids": [item.project_id for item in items],
            "copied_count": len(items),
        },
    )
    db.commit()
    return AppCopyOut(items=items)


def _env_out(db: Session, env: AppEnv) -> AppEnvOut:
    host_ids = [h.host_id for h in db.query(AppEnvHost).filter_by(app_env_id=env.id).all()]
    node_ids = [n.node_id for n in db.query(AppEnvNode).filter_by(app_env_id=env.id).all()]
    host_names = [
        h.name
        for h in db.query(Host).filter(Host.id.in_(host_ids)).all()
    ] if host_ids else []
    node_names = [
        n.name
        for n in db.query(CmdbNode).filter(CmdbNode.id.in_(node_ids)).all()
    ] if node_ids else []
    reg = db.query(ImageRegistry).filter(ImageRegistry.id == env.registry_id).first() if env.registry_id else None
    git_reg = (
        db.query(ImageRegistry).filter(ImageRegistry.id == env.git_registry_id).first()
        if getattr(env, "git_registry_id", None)
        else None
    )
    return AppEnvOut(
        id=env.id,
        app_id=env.app_id,
        env_name=env.env_name,
        deploy_type=getattr(env, "deploy_type", None) or "docker",
        registry_id=env.registry_id,
        registry_name=reg.name if reg else None,
        image_repo=env.image_repo,
        git_repo_url=env.git_repo_url,
        git_registry_id=getattr(env, "git_registry_id", None),
        git_registry_name=git_reg.name if git_reg else None,
        git_workdir=env.git_workdir,
        git_ref_mode=getattr(env, "git_ref_mode", "both") or "both",
        git_ref_filter=getattr(env, "git_ref_filter", None),
        image_tag_filter=getattr(env, "image_tag_filter", None),
        build_language=getattr(env, "build_language", None),
        build_language_version=getattr(env, "build_language_version", None),
        auto_install_runtime=bool(getattr(env, "auto_install_runtime", True)),
        build_container_image=getattr(env, "build_container_image", None),
        build_script=getattr(env, "build_script", None),
        publish_target=getattr(env, "publish_target", "remote") or "remote",
        publish_mode=getattr(env, "publish_mode", "auto") or "auto",
        approval_required=bool(getattr(env, "approval_required", False)),
        binary_artifact_path=getattr(env, "binary_artifact_path", None),
        deploy_script=env.deploy_script,
        container_port=env.container_port,
        health_check_url=env.health_check_url,
        port_mappings=env.port_mappings,
        network_mode=env.network_mode,
        container_args=env.container_args,
        host_ids=host_ids,
        node_ids=node_ids,
        host_names=host_names,
        node_names=node_names,
        resolved_host_count=count_env_hosts(db, env),
    )


@router.get("/{project_id}/apps-with-envs", response_model=list[AppWithEnvsOut])
def list_apps_with_envs(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:view")),
):
    _require_project_member(db, user, project_id)
    apps = db.query(App).filter(App.project_id == project_id).order_by(App.id.desc()).all()
    if not user.is_superuser:
        apps = [a for a in apps if auth_engine.has_app_scope(db, user, a.id)]
    result = []
    for app in apps:
        envs = db.query(AppEnv).filter(AppEnv.app_id == app.id).all()
        base = AppOut.model_validate(app)
        result.append(
            AppWithEnvsOut(
                **base.model_dump(),
                envs=[_env_out(db, e) for e in envs],
            )
        )
    return result


@router.get("/{project_id}/apps/{app_id}/envs", response_model=list[AppEnvOut])
def list_app_envs(
    project_id: int,
    app_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:view")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    if not user.is_superuser and not auth_engine.has_app_scope(db, user, app_id):
        raise HTTPException(status_code=403, detail="无权查看该应用配置")
    envs = db.query(AppEnv).filter(AppEnv.app_id == app_id).all()
    return [_env_out(db, e) for e in envs]


@router.post("/{project_id}/apps/{app_id}/envs", response_model=AppEnvOut, status_code=status.HTTP_201_CREATED)
def create_app_env(
    project_id: int,
    app_id: int,
    body: AppEnvCreate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    env_name = validate_env_code(db, body.env_name)
    deploy_type = (body.deploy_type or "docker").strip().lower()
    if deploy_type not in ("docker", "git"):
        raise HTTPException(status_code=400, detail="发布方式仅支持 docker 或 git")
    publish_target = (body.publish_target or "remote").strip().lower()
    if publish_target not in ("local", "remote"):
        raise HTTPException(status_code=400, detail="发布目标仅支持 local 或 remote")
    host_ids, node_ids = _normalize_git_env_bindings(deploy_type, publish_target, body.host_ids, body.node_ids)
    _validate_env_bindings(deploy_type, publish_target, host_ids, node_ids)
    if deploy_type == "git":
        _validate_git_registry(db, body.git_registry_id)
    _validate_app_env_payload(
        deploy_type,
        build_script=body.build_script,
        deploy_script=body.deploy_script,
        build_container_image=body.build_container_image,
        git_workdir=body.git_workdir,
        git_repo_url=body.git_repo_url,
        image_repo=body.image_repo,
    )
    env = AppEnv(
        app_id=app_id,
        env_name=env_name,
        deploy_type=deploy_type,
        registry_id=body.registry_id,
        image_repo=body.image_repo,
        git_repo_url=body.git_repo_url,
        git_registry_id=body.git_registry_id,
        git_workdir=body.git_workdir,
        git_ref_mode=(body.git_ref_mode or "both").strip().lower(),
        git_ref_filter=(body.git_ref_filter or "").strip() or None,
        image_tag_filter=(body.image_tag_filter or "").strip() or None,
        build_language="none" if deploy_type == "git" else body.build_language,
        build_language_version=None if deploy_type == "git" else body.build_language_version,
        auto_install_runtime=False if deploy_type == "git" else body.auto_install_runtime,
        build_container_image=(body.build_container_image or "").strip() or None if deploy_type == "git" else None,
        build_script=body.build_script,
        publish_target=publish_target,
        publish_mode=(body.publish_mode or "auto").strip().lower(),
        approval_required=body.approval_required,
        binary_artifact_path=body.binary_artifact_path,
        deploy_script=body.deploy_script,
        container_port=body.container_port,
        health_check_url=body.health_check_url,
        port_mappings=body.port_mappings,
        network_mode=body.network_mode,
        container_args=body.container_args,
        env_vars=body.env_vars,
        volumes=body.volumes,
    )
    db.add(env)
    db.flush()
    _set_env_bindings(db, env.id, host_ids, node_ids)
    _audit_project(
        db,
        user,
        request,
        "app_env:create",
        project_id=project_id,
        resource_type="app_env",
        resource_id=env.id,
        detail={
            "app_id": app_id,
            "app_name": app.name,
            "env_name": env.env_name,
            "deploy_type": deploy_type,
            "publish_target": publish_target,
        },
    )
    db.commit()
    db.refresh(env)
    return _env_out(db, env)


@router.put("/{project_id}/apps/{app_id}/envs/{env_id}", response_model=AppEnvOut)
def update_app_env(
    project_id: int,
    app_id: int,
    env_id: int,
    body: AppEnvUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    env = db.query(AppEnv).filter(AppEnv.id == env_id, AppEnv.app_id == app_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="环境不存在")
    if body.env_name is not None:
        new_env_name = validate_env_code(db, body.env_name)
        if new_env_name != env.env_name:
            conflict = (
                db.query(AppEnv)
                .filter(AppEnv.app_id == app_id, AppEnv.env_name == new_env_name, AppEnv.id != env_id)
                .first()
            )
            if conflict:
                raise HTTPException(status_code=400, detail=f"该应用下已存在环境「{new_env_name}」")
            env.env_name = new_env_name
    changes = sorted(body.model_dump(exclude_unset=True).keys())
    for field in (
        "deploy_type",
        "registry_id",
        "image_repo",
        *_GIT_ENV_FIELDS,
        "container_port",
        "health_check_url",
        "port_mappings",
        "network_mode",
        "container_args",
        "env_vars",
        "volumes",
    ):
        val = getattr(body, field)
        if val is not None:
            setattr(env, field, val)
    deploy_type = (env.deploy_type or "docker").strip().lower()
    publish_target = (env.publish_target or "remote").strip().lower()
    if body.git_registry_id is not None:
        _validate_git_registry(db, body.git_registry_id)
    host_ids = body.host_ids if body.host_ids is not None else [
        h.host_id for h in db.query(AppEnvHost).filter_by(app_env_id=env_id).all()
    ]
    node_ids = body.node_ids if body.node_ids is not None else [
        n.node_id for n in db.query(AppEnvNode).filter_by(app_env_id=env_id).all()
    ]
    host_ids, node_ids = _normalize_git_env_bindings(deploy_type, publish_target, host_ids, node_ids)
    _validate_env_bindings(deploy_type, publish_target, host_ids, node_ids)
    if body.host_ids is not None or body.node_ids is not None or deploy_type == "git":
        _set_env_bindings(db, env_id, host_ids, node_ids)
    if deploy_type == "git":
        _clear_git_runtime_settings(env)
    if body.build_container_image is not None and deploy_type == "git":
        env.build_container_image = (body.build_container_image or "").strip() or None
    elif deploy_type != "git":
        env.build_container_image = None
    _validate_app_env_payload(
        deploy_type,
        build_script=env.build_script,
        deploy_script=env.deploy_script,
        build_container_image=env.build_container_image,
        git_workdir=env.git_workdir,
        git_repo_url=env.git_repo_url,
        image_repo=env.image_repo,
    )
    if changes:
        _audit_project(
            db,
            user,
            request,
            "app_env:update",
            project_id=project_id,
            resource_type="app_env",
            resource_id=env_id,
            detail={
                "app_id": app_id,
                "app_name": app.name,
                "env_name": env.env_name,
                "changes": changes,
            },
        )
    db.commit()
    db.refresh(env)
    return _env_out(db, env)


@router.post("/{project_id}/apps/{app_id}/envs/{env_id}/copy", response_model=AppEnvCopyOut)
def copy_app_env(
    project_id: int,
    app_id: int,
    env_id: int,
    body: AppEnvCopyBody,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    env = db.query(AppEnv).filter(AppEnv.id == env_id, AppEnv.app_id == app_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="任务不存在")
    if not body.target_project_ids:
        raise HTTPException(status_code=400, detail="请选择目标项目")

    items: list[AppEnvCopyItemOut] = []
    for target_id in dict.fromkeys(body.target_project_ids):
        if target_id == project_id:
            continue
        target = db.query(Project).filter(Project.id == target_id, Project.is_active.is_(True)).first()
        if not target:
            raise HTTPException(status_code=404, detail=f"目标项目 {target_id} 不存在或已停用")
        if not auth_engine.is_project_member(db, user, target_id):
            raise HTTPException(status_code=403, detail=f"非项目「{target.name}」成员，无法复制")
        target_app = _get_or_create_app_for_env_copy(db, target, app)
        if db.query(AppEnv).filter(AppEnv.app_id == target_app.id, AppEnv.env_name == env.env_name).first():
            raise HTTPException(
                status_code=400,
                detail=f"目标项目「{target.name}」的应用「{target_app.name}」已存在环境「{env.env_name}」",
            )
        new_env = _duplicate_app_env(db, env, app_id=target_app.id, env_name=env.env_name)
        items.append(
            AppEnvCopyItemOut(
                project_id=target.id,
                project_name=target.name,
                app_id=target_app.id,
                app_name=target_app.name,
                env_id=new_env.id,
                env_name=new_env.env_name,
            )
        )
    if not items:
        raise HTTPException(status_code=400, detail="未选择有效的目标项目")
    _audit_project(
        db,
        user,
        request,
        "app_env:copy",
        project_id=project_id,
        resource_type="app_env",
        resource_id=env_id,
        detail={
            "source_env_id": env_id,
            "source_env_name": env.env_name,
            "source_app_id": app_id,
            "source_app_name": app.name,
            "copied_count": len(items),
            "targets": [item.model_dump() for item in items],
        },
    )
    db.commit()
    return AppEnvCopyOut(items=items)


@router.delete("/{project_id}/apps/{app_id}/envs/{env_id}", response_model=MessageOut)
def delete_app_env(
    project_id: int,
    app_id: int,
    env_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("app:manage")),
):
    _require_project_member(db, user, project_id)
    app = db.query(App).filter(App.id == app_id, App.project_id == project_id).first()
    if not app:
        raise HTTPException(status_code=404, detail="应用不存在")
    env = db.query(AppEnv).filter(AppEnv.id == env_id, AppEnv.app_id == app_id).first()
    if not env:
        raise HTTPException(status_code=404, detail="任务不存在")
    env_name = env.env_name
    active = (
        db.query(PipelineRun)
        .filter(
            PipelineRun.app_env_id == env_id,
            PipelineRun.status.in_(("pending", "running", "queued", "pending_approval")),
        )
        .first()
    )
    if active:
        raise HTTPException(status_code=409, detail="该任务有进行中的发布，请等待完成后再删除")
    run_count = db.query(PipelineRun).filter(PipelineRun.app_env_id == env_id).count()
    _audit_project(
        db,
        user,
        request,
        "app_env:delete",
        project_id=project_id,
        resource_type="app_env",
        resource_id=env_id,
        detail={"app_id": app_id, "app_name": app.name, "env_name": env_name, "pipeline_runs": run_count},
    )
    db.query(AppEnvHost).filter(AppEnvHost.app_env_id == env_id).delete(synchronize_session=False)
    db.query(AppEnvNode).filter(AppEnvNode.app_env_id == env_id).delete(synchronize_session=False)
    db.delete(env)
    db.commit()
    if run_count:
        return MessageOut(message=f"删除成功，已移除 {run_count} 条发布记录")
    return MessageOut(message="删除成功")
