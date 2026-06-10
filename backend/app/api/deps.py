from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, joinedload

from app.core.auth_cookies import read_access_token
from app.core.database import get_db
from app.core.security import decode_access_token
from app.models import Role, User
from app.services.project_scope import resolve_project_id
from app.services.token_version_service import verify_token_payload_for_user

security = HTTPBearer(auto_error=False)


def _resolve_token(request: Request, credentials: HTTPAuthorizationCredentials | None) -> str | None:
    if credentials and credentials.credentials:
        return credentials.credentials
    return read_access_token(request)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    raw_token = _resolve_token(request, credentials)
    if not raw_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="未登录")
    payload = decode_access_token(raw_token)
    if not payload or "sub" not in payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="无效令牌")
    user = (
        db.query(User)
        .options(joinedload(User.roles).joinedload(Role.permissions))
        .filter(User.id == int(payload["sub"]), User.is_active.is_(True))
        .first()
    )
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户不存在或已禁用")
    if not verify_token_payload_for_user(payload, user):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="登录已失效，请重新登录",
        )
    return user


def get_current_superuser(user: User = Depends(get_current_user)) -> User:
    if not user.is_superuser:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="需要超级管理员权限")
    return user


def get_current_project_id(
    project_id_header: str | None = Header(default=None, alias="X-Project-Id"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> int:
    if not project_id_header:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="请先选择当前项目")
    try:
        project_id = int(project_id_header)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="无效的项目 ID") from exc
    return resolve_project_id(db, user, project_id)


def get_optional_project_id(
    project_id_header: str | None = Header(default=None, alias="X-Project-Id"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> int | None:
    if not project_id_header:
        return None
    try:
        project_id = int(project_id_header)
    except ValueError:
        return None
    return resolve_project_id(db, user, project_id)
