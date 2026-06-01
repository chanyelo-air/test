"""商业版 License 签名校验（RSA-PSS + SHA256）。"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import socket
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from app.core.config import settings

logger = logging.getLogger(__name__)

LICENSE_PREFIX = "OPS1"
PUBLIC_KEY_PATH = Path(__file__).resolve().parent / "license_public.pem"
DATA_LICENSE_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "license.key"

_validated: "LicenseInfo | None" = None
_checked: bool = False


@dataclass(frozen=True)
class LicenseInfo:
    customer: str
    edition: str
    issued_at: str
    expires_at: str
    bind_fingerprint: str | None
    features: tuple[str, ...]

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "customer": self.customer,
            "edition": self.edition,
            "issued_at": self.issued_at,
            "expires_at": self.expires_at,
            "bind_fingerprint": self.bind_fingerprint,
            "features": list(self.features),
            "valid": True,
        }


class LicenseError(Exception):
    pass


def instance_fingerprint() -> str:
    """当前实例指纹（hostname 哈希，用于 License 绑定）。"""
    host = socket.gethostname().strip().lower()
    return hashlib.sha256(host.encode("utf-8")).hexdigest()[:32]


def _b64url_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def _load_public_key():
    if not PUBLIC_KEY_PATH.is_file():
        raise LicenseError(f"缺少 License 公钥文件: {PUBLIC_KEY_PATH.name}")
    pem = PUBLIC_KEY_PATH.read_bytes()
    return serialization.load_pem_public_key(pem)


def _resolve_license_key() -> str:
    if settings.license_key.strip():
        return settings.license_key.strip()
    file_path = settings.license_file.strip()
    if file_path:
        path = Path(file_path)
        if path.is_file():
            return path.read_text(encoding="utf-8").strip()
    if DATA_LICENSE_PATH.is_file():
        return DATA_LICENSE_PATH.read_text(encoding="utf-8").strip()
    return ""


def _parse_expires(expires_at: str) -> datetime:
    raw = expires_at.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def verify_license_token(token: str) -> LicenseInfo:
    token = token.strip()
    if not token:
        raise LicenseError("License 为空")

    parts = token.split(".")
    if len(parts) != 3 or parts[0] != LICENSE_PREFIX:
        raise LicenseError("License 格式无效（应为 OPS1.<payload>.<signature>）")

    payload_bytes = _b64url_decode(parts[1])
    signature = _b64url_decode(parts[2])

    public_key = _load_public_key()
    try:
        public_key.verify(
            signature,
            payload_bytes,
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise LicenseError("License 签名无效") from exc

    try:
        payload = json.loads(payload_bytes.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise LicenseError("License 载荷解析失败") from exc

    if payload.get("edition") != "commercial":
        raise LicenseError("License 版本不匹配")

    expires_at = str(payload.get("expires_at") or "")
    if not expires_at:
        raise LicenseError("License 缺少过期时间")
    if _parse_expires(expires_at) < datetime.now(timezone.utc):
        raise LicenseError(f"License 已过期（{expires_at}）")

    bind_fp = payload.get("bind_fingerprint")
    if bind_fp:
        current = instance_fingerprint()
        if str(bind_fp).lower() != current.lower():
            raise LicenseError("License 与当前实例不匹配（bind_fingerprint）")

    features_raw = payload.get("features") or ["*"]
    if not isinstance(features_raw, list):
        features_raw = ["*"]
    features = tuple(str(f) for f in features_raw)

    return LicenseInfo(
        customer=str(payload.get("customer") or "Unknown"),
        edition="commercial",
        issued_at=str(payload.get("issued_at") or ""),
        expires_at=expires_at,
        bind_fingerprint=str(bind_fp) if bind_fp else None,
        features=features,
    )


def _wants_commercial_edition() -> bool:
    return settings.app_edition.lower() not in ("opensource", "oss", "community")


def _is_production() -> bool:
    return settings.app_env.lower() in ("production", "prod")


def get_validated_license() -> LicenseInfo | None:
    return _validated


def is_license_active() -> bool:
    return _validated is not None


def validate_startup_license() -> LicenseInfo | None:
    """启动时校验 License；结果缓存于进程内。"""
    global _validated, _checked
    if _checked:
        return _validated
    _checked = True

    if not _wants_commercial_edition():
        logger.info("当前为开源版 (APP_EDITION=%s)，跳过 License 校验", settings.app_edition)
        return None

    token = _resolve_license_key()
    if not token:
        if _is_production():
            raise RuntimeError(
                "商业版生产环境必须配置有效 LICENSE_KEY 或 data/license.key。"
                "使用 scripts/generate_license.py 生成授权。"
            )
        if settings.license_dev_skip:
            logger.warning(
                "商业版开发模式：未配置 License，已启用 LICENSE_DEV_SKIP（生产环境不可用）"
            )
            return None
        raise RuntimeError(
            "商业版需要有效 License。请设置 LICENSE_KEY 或 LICENSE_DEV_SKIP=true（仅开发）。"
        )

    try:
        _validated = verify_license_token(token)
    except LicenseError as exc:
        if _is_production():
            raise RuntimeError(f"License 校验失败: {exc}") from exc
        raise RuntimeError(f"License 校验失败: {exc}") from exc

    logger.info(
        "License 校验通过: customer=%s expires=%s",
        _validated.customer,
        _validated.expires_at,
    )
    return _validated


def license_public_info() -> dict[str, Any] | None:
    if _validated:
        return _validated.to_public_dict()
    if not _wants_commercial_edition():
        return None
    return {"valid": False, "customer": None, "expires_at": None}
