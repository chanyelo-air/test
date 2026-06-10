"""CSRF 双提交 Cookie：非 HttpOnly，供前端读取并放入 X-CSRF-Token 请求头。"""

from __future__ import annotations

import secrets

from fastapi import Response

from app.core.config import settings

CSRF_COOKIE = "ops_csrf_token"
CSRF_HEADER = "X-CSRF-Token"


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response: Response, token: str | None = None) -> str:
    value = token or generate_csrf_token()
    # 不设置 domain，限制为当前 Host，降低子域名接管导致的 CSRF 风险
    response.set_cookie(
        key=CSRF_COOKIE,
        value=value,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.jwt_access_token_expire_minutes * 60,
        path="/",
    )
    return value


def clear_csrf_cookie(response: Response) -> None:
    response.delete_cookie(
        key=CSRF_COOKIE,
        path="/",
        secure=settings.cookie_secure,
        samesite="lax",
    )


def read_csrf_cookie(request) -> str | None:
    token = request.cookies.get(CSRF_COOKIE)
    return token.strip() if token else None
