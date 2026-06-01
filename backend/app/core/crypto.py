import base64
import hashlib
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import settings


def _derive_key() -> bytes:
    raw = settings.aes_master_key.encode("utf-8")
    return hashlib.sha256(raw).digest()


def encrypt_secret(plaintext: str) -> str:
    key = _derive_key()
    nonce = os.urandom(12)
    aesgcm = AESGCM(key)
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.b64encode(nonce + ciphertext).decode("ascii")


def decrypt_secret(encrypted: str) -> str:
    key = _derive_key()
    data = base64.b64decode(encrypted.encode("ascii"))
    nonce, ciphertext = data[:12], data[12:]
    aesgcm = AESGCM(key)
    return aesgcm.decrypt(nonce, ciphertext, None).decode("utf-8")


def try_decrypt_secret(value: str) -> str:
    """解密已加密值；非加密格式则原样返回（兼容历史明文）。"""
    if not value:
        return value
    try:
        return decrypt_secret(value)
    except Exception:
        return value
