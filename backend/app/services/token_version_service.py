"""JWT token_version：权限/密码变更后使旧 Token 失效。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import User, UserRole


def user_token_version(user: User) -> int:
    return int(getattr(user, "token_version", None) or 1)


def token_extra_for_user(user: User, **extra: str) -> dict[str, str]:
    payload = {"username": user.username, "tv": str(user_token_version(user))}
    payload.update({k: str(v) for k, v in extra.items() if v is not None})
    return payload


def verify_token_payload_for_user(payload: dict, user: User) -> bool:
    if not payload or "sub" not in payload:
        return False
    try:
        token_tv = int(payload.get("tv", -1))
    except (TypeError, ValueError):
        return False
    return token_tv == user_token_version(user)


def bump_user_token_version(db: Session, user_id: int) -> None:
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        return
    user.token_version = user_token_version(user) + 1
    db.commit()


def bump_users_with_role(db: Session, role_id: int) -> None:
    user_ids = [
        row[0]
        for row in db.query(UserRole.user_id).filter(UserRole.role_id == role_id).distinct().all()
    ]
    if not user_ids:
        return
    for uid in user_ids:
        user = db.query(User).filter(User.id == uid).first()
        if user:
            user.token_version = user_token_version(user) + 1
    db.commit()
