from sqlalchemy.orm import Session, joinedload

from app.core.security import get_password_hash, verify_password
from app.models import AuthSource, Permission, Role, User, UserRole
from app.services.ldap import ldap_service


def get_user_permissions(user: User) -> set[str]:
    if user.is_superuser:
        return {"*"}
    codes: set[str] = set()
    for role in user.roles:
        for perm in role.permissions:
            codes.add(perm.code)
    return codes


def authenticate_local(db: Session, username: str, password: str) -> User | None:
    user = (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.username == username, User.is_active.is_(True))
        .first()
    )
    if not user or not user.hashed_password:
        return None
    if user.auth_source == AuthSource.LDAP:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def authenticate_ldap(db: Session, username: str, password: str) -> User | None:
    profile = ldap_service.authenticate(db, username, password)
    if not profile:
        return None
    user = (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.username == username)
        .first()
    )
    if user:
        if not user.is_active:
            return None
        user.auth_source = AuthSource.LDAP
        user.hashed_password = None
        if profile.get("display_name"):
            user.display_name = profile["display_name"]
        if profile.get("email"):
            user.email = profile["email"]
        db.commit()
        return (
            db.query(User)
            .options(joinedload(User.roles).joinedload(Role.permissions))
            .filter(User.id == user.id)
            .first()
        )
    user = User(
        username=profile["username"],
        display_name=profile.get("display_name"),
        email=profile.get("email"),
        auth_source=AuthSource.LDAP,
        hashed_password=None,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.id == user.id)
        .first()
    )


def create_user(db: Session, data: dict, role_ids: list[int]) -> User:
    user = User(
        username=data["username"],
        email=data.get("email"),
        display_name=data.get("display_name"),
        hashed_password=get_password_hash(data["password"]),
        auth_source=AuthSource.LOCAL,
        is_active=data.get("is_active", True),
    )
    db.add(user)
    db.flush()
    for role_id in role_ids:
        db.add(UserRole(user_id=user.id, role_id=role_id))
    db.commit()
    db.refresh(user)
    return user


def assign_default_role(db: Session, user: User, role_name: str = "viewer") -> None:
    role = db.query(Role).filter(Role.name == role_name).first()
    if role:
        exists = db.query(UserRole).filter_by(user_id=user.id, role_id=role.id).first()
        if not exists:
            db.add(UserRole(user_id=user.id, role_id=role.id))
            db.commit()
