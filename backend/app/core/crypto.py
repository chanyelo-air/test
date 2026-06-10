import base64
import hashlib
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import settings

_KDF_SALT = b"OpsPlatform-AES-GCM-v2"
_KDF_INFO = b"secret-encryption"


def _derive_key_legacy() -> bytes:
    raw = settings.aes_master_key.encode("utf-8")
    return hashlib.sha256(raw).digest()


def _derive_key() -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=_KDF_SALT,
        info=_KDF_INFO,
    )
    return hkdf.derive(settings.aes_master_key.encode("utf-8"))


def _decryption_keys() -> tuple[bytes, ...]:
    return (_derive_key(), _derive_key_legacy())


def encrypt_secret(plaintext: str) -> str:
    key = _derive_key()
    nonce = os.urandom(12)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(encrypted: str) -> str:
    data = base64.b64decode(encrypted.encode("ascii"))
    nonce, ciphertext = data[:12], data[12:]
    last_error: Exception | None = None
    for key in _decryption_keys():
        try:
            aesgcm = AESGCM(key)
            return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")
        except Exception as exc:
            last_error = exc
            continue
    if last_error:
        raise last_error
    raise ValueError("decrypt failed")


def try_decrypt_secret(value: str) -> str:
    """解密已加密值；非加密格式则原样返回（兼容历史明文）。"""
    if not value:
        return value
    try:
        return decrypt_secret(value)
    except Exception:
        return value
