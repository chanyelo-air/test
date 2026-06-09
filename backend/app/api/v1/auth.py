from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.auth_cookies import clear_access_token_cookie, set_access_token_cookie
from app.core.database import get_db
from app.core.security import create_access_token
from app.models import AuthSource, User
from app.core.csrf import set_csrf_cookie, clear_csrf_cookie
from app.schemas import CsrfTokenOut, LoginRequest, MenuItem, MessageOut, PermissionOut, RoleOut, Token, UserOut
from app.services.auth_service import authenticate_ldap, authenticate_local, get_user_permissions
from app.services.login_rate_limit import clear_login_failures, is_login_allowed, record_login_failure
from app.services.system_settings_service import ldap_enabled as ldap_is_enabled

router = APIRouter(prefix="/auth", tags=["认证"])


MENU_DEFINITION: list[MenuItem] = [
    MenuItem(path="/dashboard", title="总览", icon="Odometer", permission="dashboard:view"),
    MenuItem(
        path="/cmdb",
        title="CMDB",
        icon="Monitor",
        permission="cmdb:view",
        children=[
            MenuItem(path="/cmdb/tree", title="资产目录", permission="cmdb:view"),
        ],
    ),
    MenuItem(
        path="/secrets",
        title="密钥中心",
        icon="Key",
        permission=None,
        children=[
            MenuItem(path="/cmdb/credentials", title="凭证管理", permission="credential:view"),
            MenuItem(path="/cmdb/registries", title="仓库密钥", permission="registry:view"),
        ],
    ),
    MenuItem(
        path="/projects",
        title="发布中心",
        icon="Folder",
        permission="app:view",
        children=[
            MenuItem(path="/projects/apps", title="应用列表", permission="app:view"),
            MenuItem(path="/projects/envs", title="任务配置", permission="app:view"),
            MenuItem(path="/projects/pipeline", title="发布流水线", permission="pipeline:view"),
        ],
    ),
    MenuItem(
        path="/ops",
        title="作业平台",
        icon="Operation",
        permission=None,
        children=[
            MenuItem(path="/ops/jobs", title="批量作业", permission="job:view"),
            MenuItem(path="/ops/job-schedules", title="定时作业", permission="job:view"),
        ],
    ),
    MenuItem(
        path="/security",
        title="安全审计",
        icon="Lock",
        permission=None,
        children=[
            MenuItem(path="/security/sessions", title="会话审计录像", permission="security:view"),
            MenuItem(path="/security/dangerous-rules", title="危险命令规则", permission="security:view"),
        ],
    ),
    MenuItem(
        path="/tickets",
        title="工单",
        icon="Tickets",
        permission=None,
        children=[
            MenuItem(path="/tickets/access-requests", title="权限工单", permission="ticket:view"),
        ],
    ),
    MenuItem(
        path="/system",
        title="系统管理",
        icon="Setting",
        permission=None,
        children=[
            MenuItem(path="/system/users", title="用户管理", permission="user:view"),
            MenuItem(path="/system/roles", title="角色权限", permission="role:view"),
            MenuItem(path="/system/settings", title="全局配置", permission="settings:view"),
            MenuItem(path="/system/job-marketplace", title="模板市场", permission="job:manage"),
            MenuItem(path="/system/asset-grants", title="资产授权", permission="asset_grant:view"),
            MenuItem(path="/system/audit-logs", title="审计日志", permission="audit:view"),
        ],
    ),
]


def _filter_menu(items: list[MenuItem], permissions: set[str]) -> list[MenuItem]:
    if "*" in permissions:
        filtered = items
    else:
        filtered = []
        for item in items:
            if item.children:
                children = _filter_menu(item.children, permissions)
                if not children:
                    continue
                filtered.append(item.model_copy(update={"children": children}))
                continue
            if item.permission and item.permission not in permissions:
                continue
            filtered.append(item.model_copy(update={"children": []}))

    result: list[MenuItem] = []
    for item in filtered:
        if item.children:
            result.append(item.model_copy(update={"children": item.children}))
            continue
        result.append(item.model_copy(update={"children": []}))
    return result


def _user_to_out(user: User) -> UserOut:
    perms = sorted(get_user_permissions(user) - {"*"})
    roles = [
        RoleOut(
            id=r.id,
            name=r.name,
            description=r.description,
            permissions=[PermissionOut.model_validate(p) for p in r.permissions],
        )
        for r in user.roles
    ]
    return UserOut(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        is_active=user.is_active,
        auth_source=user.auth_source.value,
        is_superuser=user.is_superuser,
        roles=roles,
        permissions=perms if not user.is_superuser else ["*"],
        created_at=user.created_at,
    )


@router.get("/csrf", response_model=CsrfTokenOut)
def issue_csrf_token(response: Response):
    """签发 CSRF Cookie（登录页与 SPA 启动时调用）。"""
    token = set_csrf_cookie(response)
    return CsrfTokenOut(csrf_token=token)


@router.post("/login", response_model=Token)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    if not is_login_allowed(client_ip, body.username):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="登录尝试过多，请稍后再试",
        )
    user: User | None = None
    if body.auth_type == "ldap":
        if not ldap_is_enabled(db):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="LDAP 未启用，请先在全局配置中开启")
        user = authenticate_ldap(db, body.username, body.password)
    else:
        user = authenticate_local(db, body.username, body.password)
    if not user:
        record_login_failure(client_ip, body.username)
        existing = (
            db.query(User)
            .filter(User.username == body.username, User.is_active.is_(True))
            .first()
        )
        if existing and body.auth_type == "local" and existing.auth_source == AuthSource.LDAP:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="该账号为 LDAP 用户，请切换为 LDAP 登录",
            )
        if (
            existing
            and body.auth_type == "ldap"
            and existing.auth_source != AuthSource.LDAP
            and existing.hashed_password
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="该账号为本地用户，请切换为「本地用户」登录",
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="用户名或密码错误")
    clear_login_failures(client_ip, body.username)
    token = create_access_token(user.id, extra={"username": user.username})
    set_access_token_cookie(response, token)
    set_csrf_cookie(response)
    return Token(access_token="", token_type="cookie")


@router.post("/logout", response_model=MessageOut)
def logout(response: Response):
    clear_access_token_cookie(response)
    clear_csrf_cookie(response)
    return MessageOut(message="已退出")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return _user_to_out(user)


@router.get("/menus", response_model=list[MenuItem])
def menus(user: User = Depends(get_current_user)):
    perms = get_user_permissions(user)
    return _filter_menu(MENU_DEFINITION, perms)

