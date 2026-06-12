"""会话 / CSRF Cookie 统一安全策略。"""

from __future__ import annotations

from typing import Literal

from app.core.config import settings

ACCESS_TOKEN_COOKIE = "ops_access_token"
ACCESS_TOKEN_COOKIE_PATH = "/api"

CSRF_COOKIE = "ops_csrf_token"
CSRF_COOKIE_PATH = "/"


def resolve_cookie_secure() -> bool:
    """HTTPS 或生产环境启用 Secure，避免明文 HTTP 传输会话 Cookie。"""
    if settings.cookie_secure:
        return True
    return settings.app_env.lower() in ("production", "prod")


def session_max_age_seconds() -> int:
    return max(60, int(settings.jwt_access_token_expire_minutes) * 60)


def auth_cookie_samesite() -> Literal["lax", "strict"]:
    """访问令牌：HTTPS/生产用 Strict，降低跨站携带风险；开发 HTTP 用 Lax。"""
    return "strict" if resolve_cookie_secure() else "lax"


def csrf_cookie_samesite() -> Literal["lax", "strict"]:
    """CSRF 双提交 Cookie：与访问令牌同策略。"""
    return auth_cookie_samesite()
