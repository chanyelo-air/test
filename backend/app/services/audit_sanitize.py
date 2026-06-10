"""审计日志 detail 脱敏（API 输出层）。"""

from __future__ import annotations

import re
from typing import Any

_COMMAND_ACTIONS = frozenset({
    "terminal:command",
    "terminal:blocked",
    "terminal:disconnect",
    "job:blocked",
})

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)(password|passwd|pwd|secret|token|apikey|api_key)\s*[=:]\s*\S+"), r"\1=***"),
    (re.compile(r"(?i)--password[=\s]+\S+"), "--password=***"),
    (re.compile(r"(?i)-p\s+\S+"), "-p ***"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}\b"), "AKIA***"),
    (re.compile(r"\b(?:ssh-rsa|ssh-ed25519|ecdsa-sha2)[^\s]+"), "***SSH_KEY***"),
]

_MAX_COMMAND_LEN = 500


def _redact_text(text: str) -> str:
    out = text
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    if len(out) > _MAX_COMMAND_LEN:
        out = out[: _MAX_COMMAND_LEN - 1] + "…"
    return out


def sanitize_audit_detail(action: str, detail: dict[str, Any] | None) -> dict[str, Any] | None:
    if not detail:
        return detail
    if action not in _COMMAND_ACTIONS:
        return detail
    sanitized = dict(detail)
    cmd = sanitized.get("command")
    if isinstance(cmd, str) and cmd.strip():
        sanitized["command"] = _redact_text(cmd)
    return sanitized
