"""HttpOnly Cookie 承载 JWT，避免前端 localStorage 暴露。"""

from __future__ import annotations

from fastapi import Request, Response

from app.core.config import settings

ACCESS_TOKEN_COOKIE = "ops_access_token"


def _cookie_secure() -> bool:
    return settings.cookie_secure


def set_access_token_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=ACCESS_TOKEN_COOKIE,
        value=token,
        httponly=True,
        secure=_cookie_secure(),
        samesite="lax",
        max_age=settings.jwt_access_token_expire_minutes * 60,
        path="/",
    )


def clear_access_token_cookie(response: Response) -> None:
    response.delete_cookie(
        key=ACCESS_TOKEN_COOKIE,
        path="/",
        secure=_cookie_secure(),
        samesite="lax",
    )


def read_access_token(request: Request) -> str | None:
    token = request.cookies.get(ACCESS_TOKEN_COOKIE)
    return token.strip() if token else None


def read_ws_access_token(websocket, *, query_token: str | None = None, x_token: str | None = None) -> str | None:
    """WebSocket：优先 Cookie，兼容旧版 query 传参（deprecated）。"""
    if x_token:
        return x_token
    if query_token:
        return query_token
    token = websocket.cookies.get(ACCESS_TOKEN_COOKIE)
    return token.strip() if token else None
