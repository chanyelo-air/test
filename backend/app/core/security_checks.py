"""生产环境启动前密钥强度检查。"""

from __future__ import annotations

import logging

from app.core.config import settings
from app.core.cookie_policy import resolve_cookie_secure

logger = logging.getLogger(__name__)

_WEAK_JWT = frozenset({"change-me-jwt", "change-me-jwt-secret-key", "change-me"})
_WEAK_AES = frozenset({"change-me-32-byte-key-for-aes!!", "change-me-32-byte-base64-or-hex-key"})
_WEAK_APP = frozenset({"change-me", "change-me-to-a-long-random-string-in-production"})
_WEAK_ADMIN_PASSWORDS = frozenset({
    "admin", "admin123", "password", "123456", "12345678", "changeme", "root", "test",
})


def _is_placeholder(value: str) -> bool:
    upper = value.upper()
    return upper.startswith("CHANGE_ME") or upper.startswith("CHANGEME")


def _is_weak_password(value: str, *, min_len: int = 12) -> bool:
    v = (value or "").strip()
    if len(v) < min_len:
        return True
    return v.lower() in _WEAK_ADMIN_PASSWORDS or _is_placeholder(v)


def _production_redis_available() -> bool:
    try:
        from app.core.database import SessionLocal
        from app.services.redis_lock import _get_redis
        from app.services.system_settings_service import redis_configured

        with SessionLocal() as db:
            if not redis_configured(db):
                return False
            return _get_redis() is not None
    except Exception:
        return False


def validate_production_secrets() -> None:
    if settings.app_env.lower() not in ("production", "prod"):
        return
    errors: list[str] = []
    if (
        settings.jwt_secret_key in _WEAK_JWT
        or _is_placeholder(settings.jwt_secret_key)
        or len(settings.jwt_secret_key) < 32
    ):
        errors.append("JWT_SECRET_KEY 过弱或未配置（生产环境至少 32 字符随机值）")
    if (
        settings.aes_master_key in _WEAK_AES
        or _is_placeholder(settings.aes_master_key)
        or len(settings.aes_master_key) < 24
    ):
        errors.append("AES_MASTER_KEY 过弱或未配置")
    if (
        settings.secret_key in _WEAK_APP
        or _is_placeholder(settings.secret_key)
        or len(settings.secret_key) < 32
    ):
        errors.append("SECRET_KEY 过弱或未配置")
    if _is_weak_password(settings.default_admin_password):
        errors.append("DEFAULT_ADMIN_PASSWORD 过弱（生产环境至少 12 字符强密码）")
    if not resolve_cookie_secure():
        errors.append("COOKIE_SECURE 在生产环境必须为 true（HTTPS 部署）")
    if not _production_redis_available():
        errors.append(
            "REDIS_URL 未配置或不可达（生产环境需 Redis：登录限速/验证码/查询限流依赖共享存储）"
        )
    if errors:
        hint = "（docker compose 请把密钥写在项目根目录 .env，不是 backend/.env）"
        raise RuntimeError("生产环境安全配置不合格: " + "; ".join(errors) + hint)


def warn_insecure_defaults() -> None:
    if settings.app_env.lower() in ("production", "prod"):
        return
    if settings.jwt_secret_key in _WEAK_JWT:
        logger.warning("JWT_SECRET_KEY 仍为默认值，请勿用于生产环境")
    if settings.aes_master_key in _WEAK_AES:
        logger.warning("AES_MASTER_KEY 仍为默认值，请勿用于生产环境")
