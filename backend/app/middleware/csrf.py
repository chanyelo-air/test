"""对 Cookie 会话的写操作校验 CSRF（双提交 + 与 JWT 绑定）。"""

from __future__ import annotations

import secrets

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.auth_cookies import read_access_token
from app.core.csrf import CSRF_COOKIE, CSRF_HEADER, read_csrf_cookie
from app.core.security import decode_access_token

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
_EXEMPT_PATHS = frozenset({"/health"})
# 登录 / 签发 CSRF 尚无 JWT，仅校验 CSRF 双提交
_SESSIONLESS_WRITE_PATHS = frozenset({
    "/api/v1/auth/login",
    "/api/v1/auth/csrf",
})
_HOOKS_PREFIX = "/api/v1/hooks/"
_UNAUTHENTICATED = JSONResponse(status_code=401, content={"detail": "未登录"})
_CSRF_FAIL = JSONResponse(
    status_code=403,
    content={"detail": "CSRF 校验失败，请刷新页面后重试"},
)


def _uses_bearer_without_cookie(request: Request) -> bool:
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return False
    return not read_access_token(request)


def _validate_csrf(request: Request) -> Response | None:
    cookie_token = read_csrf_cookie(request)
    header_token = (request.headers.get(CSRF_HEADER) or "").strip()
    if not cookie_token or not header_token:
        return _CSRF_FAIL
    if not secrets.compare_digest(cookie_token, header_token):
        return _CSRF_FAIL

    access = read_access_token(request)
    if access:
        payload = decode_access_token(access)
        jwt_csrf = payload.get("csrf") if payload else None
        if jwt_csrf and not secrets.compare_digest(str(jwt_csrf), cookie_token):
            return _CSRF_FAIL
    return None


class CsrfMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method in _SAFE_METHODS:
            return await call_next(request)

        path = request.url.path
        if path in _EXEMPT_PATHS:
            return await call_next(request)

        if _uses_bearer_without_cookie(request):
            return await call_next(request)

        access = read_access_token(request)
        if not access:
            if path in _SESSIONLESS_WRITE_PATHS:
                csrf_err = _validate_csrf(request)
                if csrf_err is not None:
                    return csrf_err
                return await call_next(request)
            if path.startswith(_HOOKS_PREFIX):
                return await call_next(request)
            return _UNAUTHENTICATED

        csrf_err = _validate_csrf(request)
        if csrf_err is not None:
            return csrf_err

        return await call_next(request)
