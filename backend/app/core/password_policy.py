"""本地用户密码强度校验。"""

from __future__ import annotations

_WEAK_PASSWORDS = frozenset(
    {
        "admin123",
        "password",
        "12345678",
        "123456789",
        "qwerty123",
        "opsplatform",
        "change-me",
    }
)


def validate_password_strength(password: str) -> None:
    pwd = password or ""
    if len(pwd) < 8:
        raise ValueError("密码至少 8 位")
    if len(pwd) > 128:
        raise ValueError("密码不能超过 128 位")
    has_letter = any(c.isalpha() for c in pwd)
    has_digit = any(c.isdigit() for c in pwd)
    if not has_letter or not has_digit:
        raise ValueError("密码须同时包含字母和数字")
    if pwd.lower() in _WEAK_PASSWORDS:
        raise ValueError("密码过于简单，请更换为更复杂的密码")
