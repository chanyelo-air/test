from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.auth_cookies import clear_access_token_cookie, read_access_token, set_access_token_cookie
from app.core.database import get_db
from app.core.security import create_access_token, decode_access_token, get_password_hash, verify_password
from app.models import User, AuthSource
from app.core.csrf import set_csrf_cookie, clear_csrf_cookie
from app.schemas import (
    ChangePasswordRequest,
    CsrfTokenOut,
    LoginCaptchaOut,
    LoginRequest,
    LoginStatusOut,
    MenuItem,
    MessageOut,
    PermissionOut,
    ProfileUpdate,
    RoleOut,
    Token,
    UserOut,
)
from app.services.login_captcha_service import create_login_captcha, verify_login_captcha
from app.services.audit_service import client_ip, record_audit
from app.services.auth_service import authenticate_ldap, authenticate_local, get_user_permissions
from app.services.login_rate_limit import (
    CaptchaIssueRateLimitError,
    check_captcha_issue_allowed,
    clear_login_failures,
    get_failure_count,
    is_captcha_required,
    is_login_allowed,
    record_captcha_issue,
    record_login_failure,
)
from app.services.system_settings_service import ldap_enabled as ldap_is_enabled
from app.services.token_version_service import token_extra_for_user, user_token_version
from app.core.password_policy import validate_password_strength

router = APIRouter(prefix="/auth", tags=["认证"])

_LOGIN_FAIL_MESSAGE = "用户名或密码错误，或登录方式不正确"


def _record_failed_login_audit(
    db: Session,
    *,
    client_ip: str,
    username: str,
    auth_type: str,
    reason: str,
) -> None:
    user = db.query(User).filter(User.username == username).first()
    record_audit(
        db,
        user_id=user.id if user else None,
        action="auth:login_failed",
        resource_type="user",
        resource_id=str(user.id) if user else username,
        detail={
            "username": username,
            "auth_type": auth_type,
            "reason": reason,
            "failure_count": get_failure_count(client_ip, username),
            "captcha_required": is_captcha_required(client_ip, username),
        },
        ip_address=client_ip,
        actor_username=username,
    )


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
        path="/database",
        title="数据库管理",
        icon="Coin",
        permission="database:view",
        children=[
            MenuItem(path="/database/instances", title="数据库实例", permission="database:view"),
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
            MenuItem(path="/security/sql-audit", title="SQL 审计", permission="audit:view"),
        ],
    ),
    MenuItem(
        path="/tickets",
        title="工单",
        icon="Tickets",
        permission=None,
        children=[
            MenuItem(path="/tickets/access-requests", title="权限工单", permission="ticket:view"),
            MenuItem(path="/tickets/sql-requests", title="SQL 工单", permission="sql_ticket:view"),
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


def _validate_new_password(password: str) -> None:
    try:
        validate_password_strength(password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _reissue_access_cookie(request: Request, response: Response, user: User) -> None:
    access = read_access_token(request)
    csrf = ""
    if access:
        payload = decode_access_token(access) or {}
        csrf = str(payload.get("csrf") or "")
    token = create_access_token(user.id, extra=token_extra_for_user(user, csrf=csrf))
    set_access_token_cookie(response, token)


@router.get("/csrf", response_model=CsrfTokenOut)
def issue_csrf_token(request: Request, response: Response):
    """签发 CSRF Cookie（登录页与 SPA 启动时调用）。"""
    csrf_token = set_csrf_cookie(response)
    access = read_access_token(request)
    if access:
        payload = decode_access_token(access)
        if payload and payload.get("sub"):
            extra = {
                k: v
                for k, v in payload.items()
                if k not in {"sub", "exp", "csrf", "tv"}
            }
            extra["csrf"] = csrf_token
            if "tv" in payload:
                extra["tv"] = str(payload["tv"])
            new_token = create_access_token(payload["sub"], extra=extra)
            set_access_token_cookie(response, new_token)
    return CsrfTokenOut(csrf_token=csrf_token)


@router.get("/login/captcha", response_model=LoginCaptchaOut)
def issue_login_captcha(request: Request):
    """签发登录图形验证码。"""
    client_ip = request.client.host if request.client else "unknown"
    try:
        check_captcha_issue_allowed(client_ip)
    except CaptchaIssueRateLimitError as exc:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)) from exc
    try:
        captcha_id, image = create_login_captcha()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    record_captcha_issue(client_ip)
    return LoginCaptchaOut(captcha_id=captcha_id, image=image)


@router.get("/login/status", response_model=LoginStatusOut)
def login_status(username: str, request: Request):
    """查询当前 IP + 用户名是否需图形验证码（不返回具体失败次数）。"""
    client_ip = request.client.host if request.client else "unknown"
    return LoginStatusOut(captcha_required=is_captcha_required(client_ip, username.strip()))


@router.post("/login", response_model=Token)
def login(body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else "unknown"
    username = body.username.strip()
    if not is_login_allowed(client_ip, username):
        _record_failed_login_audit(
            db,
            client_ip=client_ip,
            username=username,
            auth_type=body.auth_type,
            reason="rate_limited",
        )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="登录尝试过多，请稍后再试",
        )
    if is_captcha_required(client_ip, username):
        if not verify_login_captcha(body.captcha_id, body.captcha_code):
            _record_failed_login_audit(
                db,
                client_ip=client_ip,
                username=username,
                auth_type=body.auth_type,
                reason="captcha_invalid",
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="验证码错误或已过期",
            )
    user: User | None = None
    if body.auth_type == "ldap":
        if ldap_is_enabled(db):
            user = authenticate_ldap(db, username, body.password)
    else:
        user = authenticate_local(db, username, body.password)
    if not user:
        record_login_failure(client_ip, username)
        _record_failed_login_audit(
            db,
            client_ip=client_ip,
            username=username,
            auth_type=body.auth_type,
            reason="invalid_credentials",
        )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=_LOGIN_FAIL_MESSAGE)
    clear_login_failures(client_ip, username)
    csrf_token = set_csrf_cookie(response)
    token = create_access_token(user.id, extra=token_extra_for_user(user, csrf=csrf_token))
    set_access_token_cookie(response, token)
    record_audit(
        db,
        user_id=user.id,
        action="auth:login",
        resource_type="user",
        resource_id=str(user.id),
        detail={"auth_type": body.auth_type, "username": user.username},
        ip_address=client_ip,
        actor_username=user.username,
        commit=False,
    )
    db.commit()
    return Token(access_token="", token_type="cookie")


@router.post("/logout", response_model=MessageOut)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    user_id: int | None = None
    access = read_access_token(request)
    if access:
        payload = decode_access_token(access)
        if payload and payload.get("sub"):
            try:
                user_id = int(payload["sub"])
            except (TypeError, ValueError):
                user_id = None
    if user_id:
        actor = db.query(User).filter(User.id == user_id).first()
        record_audit(
            db,
            user_id=user_id,
            action="auth:logout",
            resource_type="user",
            resource_id=str(user_id),
            ip_address=client_ip(request),
            actor_username=actor.username if actor else None,
        )
    clear_access_token_cookie(response)
    clear_csrf_cookie(response)
    return MessageOut(message="已退出")


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return _user_to_out(user)


@router.patch("/me", response_model=UserOut)
def update_profile(
    body: ProfileUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    changes: list[str] = []
    if body.email is not None:
        user.email = body.email.strip() or None
        changes.append("email")
    if body.display_name is not None:
        user.display_name = body.display_name.strip() or None
        changes.append("display_name")
    if changes:
        record_audit(
            db,
            user_id=user.id,
            action="auth:profile_update",
            resource_type="user",
            resource_id=str(user.id),
            detail={"changes": changes},
            ip_address=client_ip(request),
            actor_username=user.username,
            commit=False,
        )
    db.commit()
    db.refresh(user)
    return _user_to_out(user)


@router.post("/change-password", response_model=MessageOut)
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if user.auth_source == AuthSource.LDAP:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="LDAP 用户请在目录服务中修改密码，本系统不支持修改",
        )
    if not user.hashed_password or not verify_password(body.current_password, user.hashed_password):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="当前密码不正确")
    _validate_new_password(body.new_password)
    user.hashed_password = get_password_hash(body.new_password)
    user.token_version = user_token_version(user) + 1
    record_audit(
        db,
        user_id=user.id,
        action="auth:password_change",
        resource_type="user",
        resource_id=str(user.id),
        ip_address=client_ip(request),
        actor_username=user.username,
        commit=False,
    )
    db.commit()
    db.refresh(user)
    _reissue_access_cookie(request, response, user)
    return MessageOut(message="密码已更新")


@router.get("/menus", response_model=list[MenuItem])
def menus(user: User = Depends(get_current_user)):
    perms = get_user_permissions(user)
    return _filter_menu(MENU_DEFINITION, perms)

