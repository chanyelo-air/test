"""数据库只读查询安全策略 — 防止只读用户绕过写操作限制。"""

from __future__ import annotations

import json
import re

class ReadonlyQueryError(Exception):
    """只读用户提交了写操作或危险命令。"""


_SQL_COMMENT_PREFIX = re.compile(r"^\s*(?:--|#|/\*.*?\*/)\s*", re.DOTALL)
_MYSQL_VERSIONED_COMMENT = re.compile(r"/\*!", re.I)
_WRITE_KEYWORDS_IN_SQL = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE|REPLACE|MERGE|"
    r"GRANT|REVOKE|CALL|DO|COPY|LOCK|LOAD|IMPORT|EXEC|EXECUTE"
    r")\b",
    re.I,
)
_RE_STRING_SINGLE = re.compile(r"'(?:\\'|[^'])*'")
_RE_STRING_DOUBLE = re.compile(r'"(?:\\"|[^"])*"')

_SQL_WRITE_STARTERS = frozenset({
    "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP", "TRUNCATE",
    "REPLACE", "RENAME", "GRANT", "REVOKE", "MERGE", "CALL", "DO", "COPY",
    "LOCK", "HANDLER", "LOAD", "IMPORT", "EXEC", "EXECUTE",
    "PREPARE", "DEALLOCATE", "BEGIN", "START", "COMMIT", "ROLLBACK",
    "SAVEPOINT", "RELEASE", "SET",
})

_SQL_READONLY_STARTERS = frozenset({
    "SELECT", "SHOW", "DESC", "DESCRIBE", "EXPLAIN", "WITH", "TABLE", "VALUES",
})

_REDIS_READONLY = frozenset({
    "GET", "MGET", "HGET", "HGETALL", "HMGET", "HLEN", "HEXISTS", "HKEYS", "HVALS", "HSCAN",
    "LRANGE", "LLEN", "LINDEX", "SCARD", "SMEMBERS", "SISMEMBER", "SRANDMEMBER", "SSCAN",
    "ZRANGE", "ZREVRANGE", "ZSCORE", "ZCARD", "ZCOUNT", "ZRANK", "ZSCAN",
    "TTL", "PTTL", "TYPE", "STRLEN", "EXISTS", "SCAN", "DBSIZE",
    "PING", "INFO", "TIME", "ECHO", "SLOWLOG", "MEMORY", "COMMAND", "BITCOUNT", "GETBIT",
    "RANDOMKEY", "OBJECT", "GEOPOS", "GEODIST", "GEORADIUS", "GEORADIUSBYMEMBER",
})

_REDIS_BLOCKED = frozenset({
    "FLUSHALL", "FLUSHDB", "CONFIG", "SHUTDOWN", "SLAVEOF", "REPLICAOF", "DEBUG",
    "EVAL", "EVALSHA", "SCRIPT", "SAVE", "BGSAVE", "BGREWRITEAOF", "MIGRATE", "RESTORE",
    "MONITOR", "CLIENT", "ACL", "MODULE", "SWAPDB", "FAILOVER", "RESET", "CLUSTER",
    "SET", "MSET", "HSET", "HMSET", "LPUSH", "RPUSH", "SADD", "ZADD", "DEL", "UNLINK",
    "EXPIRE", "PEXPIRE", "PERSIST", "INCR", "DECR", "APPEND", "SETEX", "SETNX",
    "KEYS",
})

_MONGODB_READONLY = frozenset({
    "FIND", "COUNT", "DISTINCT", "LISTCOLLECTIONS", "LISTINDEXES",
    "COLLSTATS", "DBSTATS", "EXPLAIN", "PING", "HELLO", "ISMASTER",
    "BUILDINFO", "GETPARAMETER", "SERVERSTATUS", "HOSTINFO", "GETCMDLINEOPTS",
})

_MONGO_WRITE_STAGES = frozenset({"$out", "$merge"})

_RE_MYSQL_SELECT_SIDE_EFFECT = re.compile(r"\bINTO\s+(OUTFILE|DUMPFILE)\b", re.I)
_RE_PG_SELECT_INTO = re.compile(r"\bSELECT\b[\s\S]*\bINTO\b", re.I)


def _strip_string_literals(sql: str) -> str:
    s = _RE_STRING_SINGLE.sub("''", sql)
    return _RE_STRING_DOUBLE.sub('""', s)


def _strip_block_comments(sql: str) -> str:
    return re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)


def has_multiple_statements(sql: str) -> bool:
    """检测是否包含多条 SQL 语句（分号分隔）。"""
    cleaned = _strip_block_comments(_strip_string_literals(sql.strip()))
    lines: list[str] = []
    for line in cleaned.split("\n"):
        if "--" in line:
            line = line[: line.index("--")]
        if "#" in line:
            line = line[: line.index("#")]
        lines.append(line)
    cleaned = "\n".join(lines).strip()
    if not cleaned:
        return False
    cleaned = cleaned.rstrip().rstrip(";").strip()
    return ";" in cleaned


def _first_keyword(sql: str) -> str:
    cleaned = _SQL_COMMENT_PREFIX.sub("", sql.strip())
    cleaned = _strip_block_comments(cleaned)
    parts = cleaned.split(None, 1)
    return parts[0].upper() if parts else ""


def _mongodb_aggregate_writes(sql: str) -> bool:
    parts = sql.strip().split(None, 2)
    if len(parts) < 3:
        return False
    try:
        pipeline = json.loads(parts[2])
    except json.JSONDecodeError:
        return True
    if not isinstance(pipeline, list):
        return True
    for stage in pipeline:
        if isinstance(stage, dict):
            for key in stage:
                if key.lower() in _MONGO_WRITE_STAGES:
                    return True
    return False


def is_write_query(sql: str, db_type: str | None) -> bool:
    """判断查询是否为写操作或危险命令（只读用户应被拒绝）。"""
    if not sql.strip():
        return False
    if db_type in ("mysql", "postgresql"):
        return _is_write_relational_sql(sql)
    if db_type == "redis":
        return _is_write_redis(sql)
    if db_type == "mongodb":
        return _is_write_mongodb(sql)
    return True


_DML_STARTERS = frozenset({"INSERT", "UPDATE", "DELETE", "REPLACE"})


def _is_dml_relational_single(sql: str) -> bool:
    return _first_keyword(sql) in _DML_STARTERS


def is_dml_write_query(sql: str, db_type: str | None) -> bool:
    """判断是否为增删改（INSERT/UPDATE/DELETE/REPLACE），用于自动开启事务。"""
    if not sql.strip():
        return False
    if db_type not in ("mysql", "postgresql"):
        return False
    if has_multiple_statements(sql):
        return any(_is_dml_relational_single(stmt) for stmt in split_sql_statements(sql))
    return _is_dml_relational_single(sql)


def is_delete_query(sql: str, db_type: str | None) -> bool:
    """判断 SQL 是否包含 DELETE 语句。"""
    if not sql.strip():
        return False
    if db_type not in ("mysql", "postgresql"):
        return False
    if has_multiple_statements(sql):
        return any(_first_keyword(stmt) == "DELETE" for stmt in split_sql_statements(sql))
    return _first_keyword(sql) == "DELETE"


def split_sql_statements(sql: str) -> list[str]:
    """按分号拆分 SQL，忽略字符串/反引号/行注释内的分号（与前端一致）。"""
    stmts: list[str] = []
    current: list[str] = []
    in_single = in_double = in_backtick = in_line_comment = False
    i = 0
    s = sql
    while i < len(s):
        c = s[i]
        next_c = s[i + 1] if i + 1 < len(s) else ""
        prev = s[i - 1] if i > 0 else ""

        if in_line_comment:
            current.append(c)
            if c == "\n":
                in_line_comment = False
            i += 1
            continue

        if not in_single and not in_double and not in_backtick and c == "-" and next_c == "-":
            in_line_comment = True
            current.append(c)
            i += 1
            continue

        if c == "'" and not in_double and not in_backtick and prev != "\\":
            in_single = not in_single
        elif c == '"' and not in_single and not in_backtick and prev != "\\":
            in_double = not in_double
        elif c == "`" and not in_single and not in_double:
            in_backtick = not in_backtick

        if c == ";" and not in_single and not in_double and not in_backtick:
            t = "".join(current).strip()
            if t:
                stmts.append(t)
            current = []
        else:
            current.append(c)
        i += 1
    tail = "".join(current).strip()
    if tail:
        stmts.append(tail)
    return stmts


def _is_write_relational_single(sql: str) -> bool:
    if _MYSQL_VERSIONED_COMMENT.search(sql):
        return True
    normalized = _strip_string_literals(_strip_block_comments(sql))
    norm_upper = normalized.upper()
    if _RE_MYSQL_SELECT_SIDE_EFFECT.search(norm_upper):
        return True
    if _RE_PG_SELECT_INTO.search(norm_upper) and "INSERT INTO" not in norm_upper:
        return True
    if _WRITE_KEYWORDS_IN_SQL.search(normalized):
        return True
    kw = _first_keyword(sql)
    if kw in _SQL_WRITE_STARTERS:
        return True
    if kw in _SQL_READONLY_STARTERS or kw == "":
        return False
    return True


def _is_write_relational_sql(sql: str) -> bool:
    if has_multiple_statements(sql):
        return any(_is_write_relational_single(stmt) for stmt in split_sql_statements(sql))
    return _is_write_relational_single(sql)


def _is_write_redis(sql: str) -> bool:
    parts = sql.strip().split(None, 1)
    cmd = parts[0].upper() if parts else ""
    if not cmd:
        return True
    if cmd in _REDIS_BLOCKED:
        return True
    return cmd not in _REDIS_READONLY


def _is_write_mongodb(sql: str) -> bool:
    parts = sql.strip().split(None, 1)
    cmd = parts[0].upper() if parts else ""
    if not cmd:
        return True
    if cmd == "AGGREGATE":
        return _mongodb_aggregate_writes(sql)
    if cmd in _MONGODB_READONLY:
        return False
    return True


def assert_readonly_query(sql: str, db_type: str | None) -> None:
    """只读用户查询校验，写操作抛出 ReadonlyQueryError。"""
    if is_write_query(sql, db_type):
        raise ReadonlyQueryError("没有写操作权限，仅允许只读查询")
