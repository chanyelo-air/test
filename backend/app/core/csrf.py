"""CSRF 双提交 Cookie：非 HttpOnly，供前端读取并放入 X-CSRF-Token 请求头。"""

from __future__ import annotations

import secrets

from fastapi import Response

from app.core.cookie_policy import (
    CSRF_COOKIE,
    CSRF_COOKIE_PATH,
    csrf_cookie_samesite,
    resolve_cookie_secure,
    session_max_age_seconds,
)

CSRF_HEADER = "X-CSRF-Token"
# 浏览器 WebSocket API 无法设置自定义头，使用 query 双提交（值仍来自非 HttpOnly Cookie）
WS_CSRF_QUERY = "csrf_token"


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response: Response, token: str | None = None) -> str:
    value = token or generate_csrf_token()
    # 不设置 domain，限制为当前 Host，降低子域名接管导致的 CSRF 风险
    response.set_cookie(
        key=CSRF_COOKIE,
        value=value,
        httponly=False,
        secure=resolve_cookie_secure(),
        samesite=csrf_cookie_samesite(),
        max_age=session_max_age_seconds(),
        path=CSRF_COOKIE_PATH,
    )
    return value


def clear_csrf_cookie(response: Response) -> None:
    response.delete_cookie(
        key=CSRF_COOKIE,
        path=CSRF_COOKIE_PATH,
        secure=resolve_cookie_secure(),
        samesite=csrf_cookie_samesite(),
    )


def read_csrf_cookie(request) -> str | None:
    token = request.cookies.get(CSRF_COOKIE)
    return token.strip() if token else None


def read_csrf_cookie_ws(websocket) -> str | None:
    token = websocket.cookies.get(CSRF_COOKIE)
    return token.strip() if token else None


def verify_ws_csrf(websocket) -> bool:
    """WebSocket 双提交：query csrf_token 须与 ops_csrf_token Cookie 一致，并与 JWT csrf 声明绑定。"""
    cookie_token = read_csrf_cookie_ws(websocket)
    query_token = (websocket.query_params.get(WS_CSRF_QUERY) or "").strip()
    if not cookie_token or not query_token:
        return False
    if not secrets.compare_digest(cookie_token, query_token):
        return False

    from app.core.auth_cookies import read_ws_access_token
    from app.core.security import decode_access_token

    access = read_ws_access_token(websocket)
    if access:
        payload = decode_access_token(access)
        jwt_csrf = payload.get("csrf") if payload else None
        if jwt_csrf and not secrets.compare_digest(str(jwt_csrf), cookie_token):
            return False
    return True
