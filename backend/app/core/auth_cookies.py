"""HttpOnly Cookie 承载 JWT，避免前端 localStorage 暴露。"""

from __future__ import annotations

from fastapi import Request, Response

from app.core.cookie_policy import (
    ACCESS_TOKEN_COOKIE,
    ACCESS_TOKEN_COOKIE_PATH,
    auth_cookie_samesite,
    resolve_cookie_secure,
    session_max_age_seconds,
)


def set_access_token_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE,
        value=token,
        httponly=True,
        secure=resolve_cookie_secure(),
        samesite=auth_cookie_samesite(),
        max_age=session_max_age_seconds(),
        path=ACCESS_TOKEN_COOKIE_PATH,
    )


def clear_access_token_cookie(response: Response) -> None:
    response.delete_cookie(
        key=ACCESS_TOKEN_COOKIE,
        path=ACCESS_TOKEN_COOKIE_PATH,
        httponly=True,
        secure=resolve_cookie_secure(),
        samesite=auth_cookie_samesite(),
    )


def read_access_token(request: Request) -> str | None:
    token = request.cookies.get(ACCESS_TOKEN_COOKIE)
    return token.strip() if token else None


def read_ws_access_token(websocket) -> str | None:
    """WebSocket 仅使用 HttpOnly 登录 Cookie 鉴权（禁止 query/header 传 token）。"""
    token = websocket.cookies.get(ACCESS_TOKEN_COOKIE)
    return token.strip() if token else None
