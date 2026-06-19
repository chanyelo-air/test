"""数据库实例与 CMDB 凭证类型的对应关系。"""
from __future__ import annotations

# 实例 db_type -> 可绑定的 cred_type（含 legacy database 通用类型）
DB_INSTANCE_CREDENTIAL_TYPES: dict[str, frozenset[str]] = {
    "mysql": frozenset({"mysql", "database"}),
    "postgresql": frozenset({"postgresql", "database"}),
    "redis": frozenset({"redis", "database"}),
    "mongodb": frozenset({"mongodb", "database"}),
}

DB_CREDENTIAL_TYPE_LABELS: dict[str, str] = {
    "mysql": "MySQL",
    "postgresql": "PostgreSQL",
    "redis": "Redis",
    "mongodb": "MongoDB",
    "database": "数据库密码（通用）",
}


def credential_matches_db_type(cred_type: str, db_type: str) -> bool:
    allowed = DB_INSTANCE_CREDENTIAL_TYPES.get(db_type)
    if not allowed:
        return False
    return cred_type in allowed
