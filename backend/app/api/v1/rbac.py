from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.api.deps import get_current_superuser, get_current_user
from app.core.database import get_db
from app.core.security import get_password_hash
from app.middleware.permissions import require_permission
from app.models import Permission, Role, RolePermission, User, UserRole
from app.schemas import (
    PermissionOut,
    RoleCreate,
    RoleOut,
    RoleUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.services.auth_service import get_user_permissions

router = APIRouter(prefix="/rbac", tags=["RBAC"])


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
        auth_source=user.auth_source.value,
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
    _: User = Depends(require_permission("role:manage")),
):
    if db.query(Role).filter(Role.name == body.name).first():
        raise HTTPException(status_code=400, detail="角色名已存在")
    role = Role(name=body.name, description=body.description)
    db.add(role)
    db.flush()
    for pid in body.permission_ids:
        db.add(RolePermission(role_id=role.id, permission_id=pid))
    db.commit()
    db.refresh(role)
    role = db.query(Role).options(joinedload(Role.permissions)).filter(Role.id == role.id).first()
    return _role_out(role)


@router.put("/roles/{role_id}", response_model=RoleOut)
def update_role(
    role_id: int,
    body: RoleUpdate,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("role:manage")),
):
    role = db.query(Role).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(status_code=404, detail="角色不存在")
    if body.name is not None:
        role.name = body.name
    if body.description is not None:
        role.description = body.description
    if body.permission_ids is not None:
        db.query(RolePermission).filter(RolePermission.role_id == role_id).delete()
        for pid in body.permission_ids:
            db.add(RolePermission(role_id=role_id, permission_id=pid))
    db.commit()
    role = db.query(Role).options(joinedload(Role.permissions)).filter(Role.id == role_id).first()
    return _role_out(role)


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
    _: User = Depends(require_permission("user:manage")),
):
    if db.query(User).filter(User.username == body.username).first():
        raise HTTPException(status_code=400, detail="用户名已存在")
    user = User(
        username=body.username,
        email=body.email,
        display_name=body.display_name,
        hashed_password=get_password_hash(body.password),
        is_active=body.is_active,
    )
    db.add(user)
    db.flush()
    for rid in body.role_ids:
        db.add(UserRole(user_id=user.id, role_id=rid))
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
    _: User = Depends(require_permission("user:manage")),
):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")
    if body.email is not None:
        user.email = body.email
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.is_active is not None:
        user.is_active = body.is_active
    if body.password:
        user.hashed_password = get_password_hash(body.password)
    if body.role_ids is not None:
        db.query(UserRole).filter(UserRole.user_id == user_id).delete()
        for rid in body.role_ids:
            db.add(UserRole(user_id=user_id, role_id=rid))
    db.commit()
    user = (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.id == user_id)
        .first()
    )
    return _user_out(user)
