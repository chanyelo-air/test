import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.models import Project, User
from app.core.crypto import encrypt_secret
from app.core.database import get_db
from app.middleware.permissions import require_any_permission, require_permission
from app.models import AppEnv, ImageRegistry, RegistryProvider
from app.schemas import (
    MessageOut,
    RegistryCreate,
    RegistryOut,
    RegistryReposSearchOut,
    RegistryTagsOut,
    RegistryUpdate,
    SecretCopyBody,
    SecretCopyItemOut,
    SecretCopyOut,
)
from app.services.auth_engine import auth_engine
from app.services.registry_service import RegistryServiceError, registry_service
from app.services.audit_service import client_ip, record_audit

router = APIRouter(prefix="/registries", tags=["镜像仓库"])


def _audit_registry(
    db: Session,
    actor: User,
    request: Request | None,
    project_id: int,
    action: str,
    registry: ImageRegistry,
    detail: dict | None = None,
) -> None:
    payload = {"name": registry.name, "provider": registry.provider.value}
    if detail:
        payload.update(detail)
    record_audit(
        db,
        user_id=actor.id,
        action=action,
        resource_type="registry",
        resource_id=str(registry.id),
        project_id=project_id,
        detail=payload,
        ip_address=client_ip(request),
        actor_username=actor.username,
        commit=False,
    )


def _get_registry(db: Session, project_id: int, registry_id: int) -> ImageRegistry:
    reg = (
        db.query(ImageRegistry)
        .filter(ImageRegistry.id == registry_id, ImageRegistry.project_id == project_id)
        .first()
    )
    if not reg:
        raise HTTPException(status_code=404, detail="镜像仓库不存在或不属于当前项目")
    return reg


def _build_secret(auth_type: str, secret: str, username: str | None) -> str:
    if auth_type == "aksk":
        try:
            data = json.loads(secret)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="AK/SK 需为 JSON：access_key、secret_key") from None
        if not data.get("access_key") or not data.get("secret_key"):
            raise HTTPException(status_code=400, detail="access_key 与 secret_key 不能为空")
        return json.dumps(
            {"auth_type": "aksk", "access_key": data["access_key"], "secret_key": data["secret_key"]}
        )
    if not secret.strip():
        raise HTTPException(status_code=400, detail="密码/凭证不能为空")
    return json.dumps({"auth_type": "password", "password": secret})


def _unique_registry_name(db: Session, project_id: int, base_name: str) -> str:
    if not db.query(ImageRegistry).filter(ImageRegistry.project_id == project_id, ImageRegistry.name == base_name).first():
        return base_name
    idx = 1
    while True:
        candidate = f"{base_name}_copy{idx if idx > 1 else ''}"
        if not db.query(ImageRegistry).filter(ImageRegistry.project_id == project_id, ImageRegistry.name == candidate).first():
            return candidate
        idx += 1


def _validate_registry_body(body: RegistryCreate) -> None:
    provider = body.provider
    if provider == RegistryProvider.GIT.value:
        if not (body.username or "").strip():
            raise HTTPException(status_code=400, detail="Git 凭证需填写用户名")
        if not (body.secret or "").strip():
            raise HTTPException(status_code=400, detail="Git 凭证需填写密码")
        return
    if provider == RegistryProvider.HARBOR.value and not body.registry_url:
        raise HTTPException(status_code=400, detail="Harbor 需填写仓库地址")
    if provider in {RegistryProvider.ALIYUN.value, RegistryProvider.TENCENT.value}:
        if not body.username:
            raise HTTPException(status_code=400, detail="云镜像仓库需填写用户名")
        if body.auth_type != "password":
            raise HTTPException(status_code=400, detail="阿里云/腾讯云请使用账号密码认证")


@router.get("", response_model=list[RegistryOut])
def list_registries(
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_any_permission("registry:view", "app:view", "app:manage")),
):
    return (
        db.query(ImageRegistry)
        .filter(ImageRegistry.project_id == project_id)
        .order_by(ImageRegistry.id.desc())
        .all()
    )


@router.post("", response_model=RegistryOut, status_code=status.HTTP_201_CREATED)
def create_registry(
    body: RegistryCreate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("registry:manage")),
):
    _validate_registry_body(body)
    registry_url = (body.registry_url or "").strip().rstrip("/")
    if body.provider == RegistryProvider.GIT.value and not registry_url:
        registry_url = "git"
    reg = ImageRegistry(
        project_id=project_id,
        name=body.name,
        provider=RegistryProvider(body.provider),
        registry_url=registry_url,
        namespace=body.namespace,
        username=body.username,
        encrypted_payload=encrypt_secret(_build_secret(body.auth_type, body.secret, body.username)),
        verify_ssl=body.verify_ssl,
        description=body.description,
    )
    db.add(reg)
    db.flush()
    _audit_registry(db, actor, request, project_id, "registry:create", reg)
    db.commit()
    db.refresh(reg)
    return reg


@router.put("/{registry_id}", response_model=RegistryOut)
def update_registry(
    registry_id: int,
    body: RegistryUpdate,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("registry:manage")),
):
    reg = _get_registry(db, project_id, registry_id)
    changes: list[str] = []
    if body.name is not None:
        reg.name = body.name
        changes.append("name")
    if body.registry_url is not None:
        reg.registry_url = body.registry_url.strip().rstrip("/")
        changes.append("registry_url")
    if body.namespace is not None:
        reg.namespace = body.namespace
        changes.append("namespace")
    if body.username is not None:
        reg.username = body.username
        changes.append("username")
    if body.verify_ssl is not None:
        reg.verify_ssl = body.verify_ssl
        changes.append("verify_ssl")
    if body.is_active is not None:
        reg.is_active = body.is_active
        changes.append("is_active")
    if body.description is not None:
        reg.description = body.description
        changes.append("description")
    if body.secret:
        auth_type = body.auth_type or "password"
        reg.encrypted_payload = encrypt_secret(_build_secret(auth_type, body.secret, reg.username))
        changes.append("secret")
    if changes:
        _audit_registry(
            db,
            actor,
            request,
            project_id,
            "registry:update",
            reg,
            {"changes": sorted(set(changes))},
        )
    db.commit()
    db.refresh(reg)
    return reg


@router.post("/{registry_id}/copy", response_model=SecretCopyOut, status_code=status.HTTP_201_CREATED)
def copy_registry(
    registry_id: int,
    body: SecretCopyBody,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    user: User = Depends(require_permission("registry:manage")),
):
    source = _get_registry(db, project_id, registry_id)
    if not body.target_project_ids:
        raise HTTPException(status_code=400, detail="请选择目标项目")

    items: list[SecretCopyItemOut] = []
    for target_id in dict.fromkeys(body.target_project_ids):
        if target_id == project_id:
            continue
        target = db.query(Project).filter(Project.id == target_id, Project.is_active.is_(True)).first()
        if not target:
            raise HTTPException(status_code=404, detail=f"目标项目 {target_id} 不存在或已停用")
        if not auth_engine.is_project_member(db, user, target_id):
            raise HTTPException(status_code=403, detail=f"非项目「{target.name}」成员，无法复制")
        copied = ImageRegistry(
            project_id=target.id,
            name=_unique_registry_name(db, target.id, source.name),
            provider=source.provider,
            registry_url=source.registry_url,
            namespace=source.namespace,
            instance_id=source.instance_id,
            region=source.region,
            username=source.username,
            encrypted_payload=source.encrypted_payload,
            verify_ssl=source.verify_ssl,
            is_active=source.is_active,
            description=source.description,
        )
        db.add(copied)
        db.flush()
        items.append(
            SecretCopyItemOut(
                project_id=target.id,
                project_name=target.name,
                id=copied.id,
                name=copied.name,
            )
        )
    if not items:
        raise HTTPException(status_code=400, detail="请选择其他项目作为复制目标")
    _audit_registry(
        db,
        user,
        request,
        project_id,
        "registry:copy",
        source,
        {
            "target_project_ids": [item.project_id for item in items],
            "copied_count": len(items),
        },
    )
    db.commit()
    return SecretCopyOut(items=items)


@router.delete("/{registry_id}", response_model=MessageOut)
def delete_registry(
    registry_id: int,
    request: Request,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    actor: User = Depends(require_permission("registry:manage")),
):
    reg = _get_registry(db, project_id, registry_id)
    git_count = db.query(AppEnv).filter(AppEnv.git_registry_id == registry_id).count()
    image_count = db.query(AppEnv).filter(AppEnv.registry_id == registry_id).count()
    _audit_registry(
        db,
        actor,
        request,
        project_id,
        "registry:delete",
        reg,
        {"git_env_count": git_count, "image_env_count": image_count},
    )
    db.delete(reg)
    db.commit()
    parts = ["删除成功"]
    if git_count:
        parts.append(f"{git_count} 个 Git 任务已解除绑定")
    if image_count:
        parts.append(f"{image_count} 个任务已解除镜像仓库绑定")
    return MessageOut(message="；".join(parts) if len(parts) > 1 else parts[0])


@router.post("/{registry_id}/test", response_model=MessageOut)
def test_registry(
    registry_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:manage")),
):
    reg = _get_registry(db, project_id, registry_id)
    if reg.provider in {RegistryProvider.GIT}:
        return MessageOut(message="Git 凭证已保存")
    try:
        registry_service.test_connection(reg)
    except RegistryServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"连接失败: {exc}") from exc
    return MessageOut(message="连接成功")


@router.get("/search/repos", response_model=RegistryReposSearchOut)
def search_repositories(
    q: str = Query(..., min_length=1),
    registry_id: int | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:view")),
):
    results: list[dict] = []
    if registry_id:
        reg = _get_registry(db, project_id, registry_id)
        if not reg.is_active:
            raise HTTPException(status_code=404, detail="镜像仓库未启用")
        if reg.provider in {RegistryProvider.GIT}:
            raise HTTPException(status_code=400, detail="该凭证类型不支持镜像搜索")
        try:
            results = registry_service.search_repositories(reg, q, limit=limit)
        except RegistryServiceError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        regs = (
            db.query(ImageRegistry)
            .filter(ImageRegistry.project_id == project_id, ImageRegistry.is_active.is_(True))
            .all()
        )
        regs = [r for r in regs if r.provider not in {RegistryProvider.GIT}]
        results = registry_service.search_all(regs, q, limit=limit)
        if not results:
            results = registry_service.legacy_harbor_search(q, limit=limit)
    return RegistryReposSearchOut(keyword=q, repositories=results)


@router.get("/{registry_id}/tags", response_model=RegistryTagsOut)
def list_repository_tags(
    registry_id: int,
    image_repo: str = Query(..., min_length=1),
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:view")),
):
    reg = _get_registry(db, project_id, registry_id)
    if reg.provider in {RegistryProvider.GIT}:
        raise HTTPException(status_code=400, detail="该凭证类型不支持查询镜像 Tag")
    try:
        tags = registry_service.list_tags(reg, image_repo)
    except RegistryServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RegistryTagsOut(registry_id=registry_id, image_repo=image_repo, tags=tags)
