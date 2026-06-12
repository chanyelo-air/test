"""生产环境启动前密钥强度检查。"""

from __future__ import annotations

import logging

from app.core.config import settings
from app.core.cookie_policy import resolve_cookie_secure

logger = logging.getLogger(__name__)

_WEAK_JWT = frozenset({"change-me-jwt", "change-me-jwt-secret-key", "change-me"})
_WEAK_AES = frozenset({"change-me-32-byte-key-for-aes!!", "change-me-32-byte-base64-or-hex-key"})
_WEAK_APP = frozenset({"change-me", "change-me-to-a-long-random-string-in-production"})


def _is_placeholder(value: str) -> bool:
    upper = value.upper()
    return upper.startswith("CHANGE_ME") or upper.startswith("CHANGEME")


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
    if not resolve_cookie_secure():
        errors.append("COOKIE_SECURE 在生产环境必须为 true（HTTPS 部署）")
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
