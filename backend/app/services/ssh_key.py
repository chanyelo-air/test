import io
import re

import paramiko
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa
from paramiko import ECDSAKey, Ed25519Key, RSAKey

_KEY_CLASSES = (Ed25519Key, ECDSAKey, RSAKey)


def normalize_key_pem(text: str) -> str:
    """规范化 PEM 私钥文本，修复粘贴时换行/空格问题。"""
    if not text or not text.strip():
        raise ValueError("私钥内容为空")

    normalized = text.strip().replace("\r\n", "\n").replace("\r", "\n")

    # 单行粘贴：在 BEGIN/END 标记处补换行
    if "\n" not in normalized and "-----BEGIN" in normalized:
        normalized = re.sub(r"(-----BEGIN [^-]+-----)\s*", r"\1\n", normalized)
        normalized = re.sub(r"\s*(-----END [^-]+-----)", r"\n\1", normalized)

    # 移除每行首尾空格，保留 PEM 结构
    lines = [line.strip() for line in normalized.split("\n") if line.strip()]
    return "\n".join(lines) + "\n"


def _detect_key_issue(text: str) -> str | None:
    upper = text.upper()
    if "BEGIN OPENSSH PUBLIC KEY" in upper or (
        "BEGIN" in upper and "PUBLIC KEY" in upper and "PRIVATE" not in upper
    ):
        return "疑似粘贴了公钥而非私钥，请粘贴 PRIVATE KEY 文件内容"
    if upper.startswith("SSH-RSA ") or upper.startswith("SSH-ED25519 "):
        return "疑似粘贴了 OpenSSH 公钥单行格式，请粘贴私钥文件"
    if "PUTTY-USER-KEY-FILE" in upper or ".PPK" in upper:
        return "不支持 PuTTY .ppk 格式，请用 puttygen 转换为 OpenSSH 或 PEM 格式"
    if "ENCRYPTED" in upper or "PROC-TYPE: 4,ENCRYPTED" in upper:
        return "私钥已加密，请填写密钥口令"
    return None


def _to_paramiko_pkey(loaded) -> paramiko.PKey:
    if isinstance(loaded, rsa.RSAPrivateKey):
        return RSAKey(key=loaded)
    if isinstance(loaded, ed25519.Ed25519PrivateKey):
        openssh_pem = loaded.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.OpenSSH,
            serialization.NoEncryption(),
        ).decode("utf-8")
        return Ed25519Key.from_private_key(io.StringIO(openssh_pem))
    if isinstance(loaded, ec.EllipticCurvePrivateKey):
        return ECDSAKey(vals=(loaded, loaded.public_key()))
    raise ValueError(f"不支持的密钥类型: {loaded.__class__.__name__}")


def _load_via_cryptography(pem: str, passphrase: str | None) -> paramiko.PKey:
    data = pem.encode("utf-8")
    password = passphrase.encode("utf-8") if passphrase else None

    loaded = None
    try:
        loaded = serialization.load_ssh_private_key(data, password=password)
    except TypeError as exc:
        if password is None:
            raise ValueError("私钥已加密，请填写密钥口令") from exc
        raise ValueError("密钥口令不正确") from exc
    except ValueError:
        pass

    if loaded is None:
        try:
            loaded = serialization.load_pem_private_key(
                data, password=password, backend=default_backend()
            )
        except TypeError as exc:
            if password is None:
                raise ValueError("私钥已加密，请填写密钥口令") from exc
            raise ValueError("密钥口令不正确") from exc
        except ValueError as exc:
            raise ValueError(f"无法解析 SSH 私钥: {exc}") from exc

    return _to_paramiko_pkey(loaded)


def load_private_key(text: str, passphrase: str | None = None) -> paramiko.PKey:
    hint = _detect_key_issue(text)
    if hint and "公钥" in hint:
        raise ValueError(hint)

    pem = normalize_key_pem(text)
    passwords: list[str | None] = []
    if passphrase:
        passwords.append(passphrase)
    passwords.append(None)

    last_error: Exception | None = None
    for pwd in passwords:
        try:
            return _load_via_cryptography(pem, pwd)
        except ValueError as exc:
            msg = str(exc)
            if "口令" in msg:
                if hint and pwd is None:
                    raise ValueError(hint) from exc
                if pwd is not None:
                    last_error = exc
                    continue
                raise
            last_error = exc
            continue
        except Exception as exc:
            last_error = exc
            continue

    for pwd in passwords:
        for key_cls in _KEY_CLASSES:
            try:
                return key_cls.from_private_key(io.StringIO(pem), password=pwd)
            except paramiko.PasswordRequiredException:
                if hint:
                    raise ValueError(hint) from None
                raise ValueError("私钥已加密，请填写密钥口令") from None
            except Exception as exc:
                last_error = exc
                continue

    if hint:
        raise ValueError(hint)
    if last_error:
        msg = str(last_error).strip() or last_error.__class__.__name__
        raise ValueError(f"无法解析 SSH 私钥: {msg}") from last_error
    raise ValueError("无法解析 SSH 私钥，请检查凭证格式（需包含完整的 BEGIN/END 行）")


def validate_private_key(text: str, passphrase: str | None = None) -> dict:
    """校验私钥可解析，返回密钥类型信息。"""
    pkey = load_private_key(text, passphrase)
    return {
        "valid": True,
        "key_type": pkey.get_name(),
        "bits": getattr(pkey, "get_bits", lambda: None)(),
    }
