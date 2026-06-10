"""SQL 查询辅助（LIKE 通配符转义等）。"""

from __future__ import annotations


def escape_like(value: str) -> str:
    """转义 LIKE/ILIKE 中的 % 与 _，避免通配符滥用。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def like_contains(value: str) -> str:
    return f"%{escape_like(value)}%"
