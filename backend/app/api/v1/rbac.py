from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_superuser, get_current_user
from app.core.database import get_db
from app.core.security import decode_access_token, get_password_hash
from app.services.token_version_service import bump_users_with_role, bump_user_token_version
from app.core.password_policy import validate_password_strength
from app.middleware.permissions import require_permission
from app.models import (
    AssetGrant,
    GranteeType,
    JobRun,
    JobTemplate,
    Permission,
    PipelineRun,
    Role,
    RolePermission,
    User,
    UserRole,
    AuthSource,
)
from app.schemas import (
    MessageOut,
    PermissionNavChildOut,
    PermissionNavGroupOut,
    PermissionOut,
    RoleCreate,
    RoleOut,
    RoleUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.services.auth_service import get_user_permissions
from app.services.audit_service import record_audit

router = APIRouter(prefix="/rbac", tags=["RBAC"])

PROTECTED_ROLE_NAMES = frozenset({"admin", "viewer"})


def _validate_user_password(password: str) -> None:
    try:
        validate_password_strength(password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _role_out(role: Role) -> RoleOut:
    return RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        permissions=[PermissionOut.model_validate(p) for p in role.permissions],
    )


def _user_out(user: User) -> UserOut:
    perms = sorted(get_user_permissions(user) - {"*"})
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        is_active=user.is_active,
        auth_source=user.auth_source.value if user.auth_source else AuthSource.LOCAL.value,
        is_superuser=user.is_superuser,
        roles=[_role_out(r) for r in user.roles],
        permissions=perms if not user.is_superuser else ["*"],
        created_at=user.created_at,
    )


@router.get("/permissions", response_model=list[PermissionOut])
def list_permissions(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("role:view")),
):
    return db.query(Permission).order_by(Permission.module, Permission.code).all()


@router.get("/permission-nav-groups", response_model=list[PermissionNavGroupOut])
def list_permission_nav_groups(_: User = Depends(require_permission("role:view"))):
    from app.config.permission_catalog import PERMISSION_NAV_GROUPS

    return [PermissionNavGroupOut.model_validate(group) for group in PERMISSION_NAV_GROUPS]


@router.get("/roles", response_model=list[RoleOut])
def list_roles(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("role:view")),
):
    roles = db.query(Role).options(joinedload(Role.permissions)).all()
    return [_role_out(r) for r in roles]


@router.post("/roles", response_model=RoleOut, status_code=status.HTTP_201_CREATED)
def create_role(
    body: RoleCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("role:manage")),
):
    if db.query(Role).filter(Role.name == body.name).first():
        raise HTTPException(status_code=400, detail="角色名已存在")
    role = Role(name=body.name, description=body.description)
    db.add(role)
    db.flush()
    for pid in body.permission_ids:
        db.add(RolePermission(role_id=role.id, permission_id=pid))
    record_audit(
        db,
        user_id=actor.id,
        action="rbac:role_create",
        resource_type="role",
        resource_id=str(role.id),
        detail={"name": role.name, "permission_ids": body.permission_ids},
        actor_username=actor.username,
        commit=False,
    )
    db.commit()
    db.refresh(role)
    role = db.query(Role).options(joinedload(Role.permissions)).filter(Role.id == role.id).first()
    return _role_out(role)


@router.put("/roles/{role_id}", response_model=RoleOut)
def update_role(
    role_id: int,
    body: RoleUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("role:manage")),
):
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    changes: list[str] = []
    if body.name is not None:
        role.name = body.name
        changes.append("name")
    if body.description is not None:
        role.description = body.description
        changes.append("description")
    if body.permission_ids is not None:
        db.query(RolePermission).filter(RolePermission.role_id == role_id).delete()
        for pid in body.permission_ids:
            db.add(RolePermission(role_id=role_id, permission_id=pid))
        bump_users_with_role(db, role_id)
        changes.append("permission_ids")
    if changes:
        record_audit(
            db,
            user_id=actor.id,
            action="rbac:role_update",
            resource_type="role",
            resource_id=str(role_id),
            detail={"name": role.name, "changes": changes},
            actor_username=actor.username,
            commit=False,
        )
    db.commit()
    role = db.query(Role).options(joinedload(Role.permissions)).filter(Role.id == role_id).first()
    return _role_out(role)


@router.delete("/roles/{role_id}", response_model=MessageOut)
def delete_role(
    role_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("role:manage")),
):
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if role.name in PROTECTED_ROLE_NAMES:
        raise HTTPException(status_code=400, detail="内置角色不可删除")
    role_name = role.name
    user_count = db.query(UserRole).filter(UserRole.role_id == role_id).count()
    if user_count > 0:
        raise HTTPException(
            status_code=400,
            detail=f"仍有 {user_count} 个用户持有该角色，请先调整用户角色后再删除",
        )
    db.query(AssetGrant).filter(
        AssetGrant.grantee_type == GranteeType.ROLE,
        AssetGrant.grantee_id == role_id,
    ).delete(synchronize_session=False)
    db.query(RolePermission).filter(RolePermission.role_id == role_id).delete(synchronize_session=False)
    db.delete(role)
    record_audit(
        db,
        user_id=actor.id,
        action="rbac:role_delete",
        resource_type="role",
        resource_id=str(role_id),
        detail={"name": role_name},
        actor_username=actor.username,
        commit=False,
    )
    db.commit()
    return MessageOut(message="角色已删除")


@router.get("/users", response_model=list[UserOut])
def list_users(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("user:view")),
):
    users = db.query(User).options(joinedload(User.roles).joinedload(Role.permissions)).all()
    return [_user_out(u) for u in users]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("user:manage")),
):
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=400, detail="用户名已存在")
    _validate_user_password(body.password)
    user = User(
        username=body.username,
        email=body.email,
        display_name=body.display_name,
        hashed_password=get_password_hash(body.password),
        auth_source=AuthSource.LOCAL,
        is_active=body.is_active,
    )
    db.add(user)
    db.flush()
    for rid in body.role_ids:
        db.add(UserRole(user_id=user.id, role_id=rid))
    record_audit(
        db,
        user_id=actor.id,
        action="rbac:user_create",
        resource_type="user",
        resource_id=str(user.id),
        detail={"username": user.username, "role_ids": body.role_ids},
        actor_username=actor.username,
        commit=False,
    )
    db.commit()
    user = (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.id == user.id)
        .first()
    )
    return _user_out(user)


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(require_permission("user:manage")),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    bump_needed = False
    changes: list[str] = []
    if body.email is not None:
        user.email = body.email
        changes.append("email")
    if body.display_name is not None:
        user.display_name = body.display_name
        changes.append("display_name")
    if body.is_active is not None:
        if user.is_superuser and not body.is_active:
            raise HTTPException(status_code=400, detail="不能禁用超级管理员")
        if user.is_active != body.is_active:
            bump_needed = True
        user.is_active = body.is_active
        changes.append("is_active")
    if body.password:
        if user.auth_source == AuthSource.LDAP:
            raise HTTPException(status_code=400, detail="LDAP 用户请在目录服务中修改密码，本系统不支持重置")
        _validate_user_password(body.password)
        user.hashed_password = get_password_hash(body.password)
        user.auth_source = AuthSource.LOCAL
        bump_needed = True
        changes.append("password")
    if body.role_ids is not None and not user.is_superuser:
        db.query(UserRole).filter(UserRole.user_id == user_id).delete()
        for rid in body.role_ids:
            db.add(UserRole(user_id=user_id, role_id=rid))
        bump_needed = True
        changes.append("role_ids")
    if bump_needed:
        bump_user_token_version(db, user_id)
    if changes:
        record_audit(
            db,
            user_id=actor.id,
            action="rbac:user_update",
            resource_type="user",
            resource_id=str(user_id),
            detail={"username": user.username, "changes": changes},
            actor_username=actor.username,
            commit=False,
        )
    db.commit()
    user = (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.id == user_id)
        .first()
    )
    return _user_out(user)


@router.delete("/users/{user_id}", response_model=MessageOut)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("user:manage")),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="不能删除当前登录账号")
    if user.is_superuser:
        raise HTTPException(status_code=400, detail="不能删除超级管理员账号")
    if db.query(PipelineRun).filter(PipelineRun.triggered_by == user_id).first():
        raise HTTPException(
            status_code=400,
            detail="该用户有关联发布记录，请禁用账号而非删除",
        )
    if db.query(JobRun).filter(JobRun.triggered_by == user_id).first():
        raise HTTPException(
            status_code=400,
            detail="该用户有关联作业记录，请禁用账号而非删除",
        )
    if db.query(JobTemplate).filter(JobTemplate.created_by == user_id).first():
        raise HTTPException(
            status_code=400,
            detail="该用户创建了作业模板，请禁用账号而非删除",
        )
    db.query(AssetGrant).filter(
        AssetGrant.grantee_type == GranteeType.USER,
        AssetGrant.grantee_id == user_id,
    ).delete(synchronize_session=False)
    db.query(UserRole).filter(UserRole.user_id == user_id).delete(synchronize_session=False)
    record_audit(
        db,
        user_id=current_user.id,
        action="rbac:user_delete",
        resource_type="user",
        resource_id=str(user_id),
        detail={"username": user.username},
        actor_username=current_user.username,
        commit=False,
    )
    db.delete(user)
    db.commit()
    return MessageOut(message="用户已删除")
