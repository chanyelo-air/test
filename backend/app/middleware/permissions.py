from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.services.auth_engine import auth_engine


def require_permission(permission_code: str):
    def checker(user=Depends(get_current_user)):
        if not auth_engine.has_func_permission(user, permission_code):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无功能权限")
        return user

    return checker


def require_any_permission(*permission_codes: str):
    """满足任一功能权限即可（用于发布中心页面复用 CMDB/密钥只读接口）。"""

    def checker(user=Depends(get_current_user)):
        if any(auth_engine.has_func_permission(user, code) for code in permission_codes):
            return user
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无功能权限")

    return checker


def require_project_scope(project_id_header: str | None = Header(default=None, alias="X-Project-Id")):
    def checker(
        user=Depends(get_current_user),
        db: Session = Depends(get_db),
        project_id: int | None = None,
    ):
        pid = project_id if project_id is not None else (int(project_id_header) if project_id_header else None)
        if pid is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少项目上下文")
        if not auth_engine.is_project_member(db, user, pid):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="非项目成员")
        return user, pid

    return checker


def triple_check_dependency(
    func_perm: str,
    asset_action: str | None = None,
    require_project: bool = False,
):
    def checker(
        user=Depends(get_current_user),
        db: Session = Depends(get_db),
        project_id_header: str | None = Header(default=None, alias="X-Project-Id"),
        host_id: int | None = None,
    ):
        project_id = int(project_id_header) if project_id_header else None
        if require_project and project_id is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少项目上下文")
        ok, msg = auth_engine.triple_check(
            db,
            user,
            func_perm=func_perm,
            host_id=host_id,
            asset_action=asset_action,
            project_id=project_id if require_project else None,
        )
        if not ok:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=msg)
        return user

    return checker
