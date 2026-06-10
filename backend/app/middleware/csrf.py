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
_CSRF_FAIL = JSONResponse(
    status_code=403,
    content={"detail": "CSRF 校验失败，请刷新页面后重试"},
)


def _uses_bearer_without_cookie(request: Request) -> bool:
    auth = request.headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return False
    return not read_access_token(request)


class CsrfMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method in _SAFE_METHODS:
            return await call_next(request)

        path = request.url.path
        if path in _EXEMPT_PATHS:
            return await call_next(request)

        if _uses_bearer_without_cookie(request):
            return await call_next(request)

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

        return await call_next(request)
