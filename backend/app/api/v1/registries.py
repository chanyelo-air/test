import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_project_id
from app.core.crypto import encrypt_secret
from app.core.database import get_db
from app.middleware.permissions import require_permission
from app.models import ImageRegistry, RegistryProvider
from app.schemas import (
    MessageOut,
    RegistryCreate,
    RegistryOut,
    RegistryReposSearchOut,
    RegistryTagsOut,
    RegistryUpdate,
)
from app.services.registry_service import RegistryServiceError, registry_service

router = APIRouter(prefix="/registries", tags=["镜像仓库"])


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


def _validate_registry_body(body: RegistryCreate) -> None:
    provider = body.provider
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
    _: object = Depends(require_permission("registry:view")),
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
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:manage")),
):
    _validate_registry_body(body)
    reg = ImageRegistry(
        project_id=project_id,
        name=body.name,
        provider=RegistryProvider(body.provider),
        registry_url=body.registry_url.strip().rstrip("/"),
        namespace=body.namespace,
        username=body.username,
        encrypted_payload=encrypt_secret(_build_secret(body.auth_type, body.secret, body.username)),
        verify_ssl=body.verify_ssl,
        description=body.description,
    )
    db.add(reg)
    db.commit()
    db.refresh(reg)
    return reg


@router.put("/{registry_id}", response_model=RegistryOut)
def update_registry(
    registry_id: int,
    body: RegistryUpdate,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:manage")),
):
    reg = _get_registry(db, project_id, registry_id)
    if body.name is not None:
        reg.name = body.name
    if body.registry_url is not None:
        reg.registry_url = body.registry_url.strip().rstrip("/")
    if body.namespace is not None:
        reg.namespace = body.namespace
    if body.username is not None:
        reg.username = body.username
    if body.verify_ssl is not None:
        reg.verify_ssl = body.verify_ssl
    if body.is_active is not None:
        reg.is_active = body.is_active
    if body.description is not None:
        reg.description = body.description
    if body.secret:
        auth_type = body.auth_type or "password"
        reg.encrypted_payload = encrypt_secret(_build_secret(auth_type, body.secret, reg.username))
    db.commit()
    db.refresh(reg)
    return reg


@router.delete("/{registry_id}", response_model=MessageOut)
def delete_registry(
    registry_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:manage")),
):
    reg = _get_registry(db, project_id, registry_id)
    db.delete(reg)
    db.commit()
    return MessageOut(message="删除成功")


@router.post("/{registry_id}/test", response_model=MessageOut)
def test_registry(
    registry_id: int,
    db: Session = Depends(get_db),
    project_id: int = Depends(get_current_project_id),
    _: object = Depends(require_permission("registry:manage")),
):
    reg = _get_registry(db, project_id, registry_id)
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
    try:
        tags = registry_service.list_tags(reg, image_repo)
    except RegistryServiceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return RegistryTagsOut(registry_id=registry_id, image_repo=image_repo, tags=tags)
