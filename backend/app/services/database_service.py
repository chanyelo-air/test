"""数据库 SQL 执行引擎 — 支持 MySQL/PostgreSQL/Redis/MongoDB。

包含连接池、慢查询日志、MongoDB 统一客户端管理。
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import OrderedDict
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.crypto import decrypt_secret
from app.core.url_safety import check_database_host
from app.models import Credential, DatabaseInstance
from app.services.database_connection_pool import lease_connection, pool_clear, pool_remove
from app.services.database_query_guard import (
    QueryConcurrencyError,
    QueryRateLimitError,
    acquire_query_slot,
)

logger = logging.getLogger(__name__)

_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_$.-]*$")

# ── 慢查询阈值（秒） ────────────────────────────────────────────────────────
SLOW_QUERY_THRESHOLD = 5.0
DEFAULT_QUERY_PAGE_SIZE = 10
MAX_QUERY_PAGE_SIZE = 100
COUNT_QUERY_TIMEOUT_SEC = 3.0

# 写事务会话上限与空闲回收
_TX_MAX_SESSIONS = 50
_TX_IDLE_SECONDS = 600


class DatabaseError(Exception):
    pass


# Redis/Mongo 客户端缓存（线程安全客户端，按 key 互斥借还）
_redis_mongo_store: OrderedDict[str, dict[str, Any]] = OrderedDict()
_redis_mongo_lock = threading.Lock()


def _close_client(entry: dict[str, Any] | None) -> None:
    if not entry:
        return
    conn = entry.get("conn")
    if conn is not None:
        try:
            close_fn = entry.get("close_fn")
            if close_fn:
                close_fn(conn)
            elif hasattr(conn, "close"):
                conn.close()
        except Exception:
            pass


def _pool_get_client(key: str) -> Any | None:
    with _redis_mongo_lock:
        entry = _redis_mongo_store.get(key)
        return entry["conn"] if entry else None


def _pool_put_client(key: str, conn: Any, *, close_fn: Any = None) -> None:
    with _redis_mongo_lock:
        while len(_redis_mongo_store) >= 16:
            _, oldest = _redis_mongo_store.popitem(last=False)
            _close_client(oldest)
        _redis_mongo_store[key] = {"conn": conn, "close_fn": close_fn}


def _pool_remove_client(key: str) -> None:
    with _redis_mongo_lock:
        _close_client(_redis_mongo_store.pop(key, None))


# ── 用户会话级活跃库（不写入共享实例配置） ───────────────────────────────────

_session_db: dict[str, str] = {}
_session_db_lock = threading.Lock()


def _session_db_key(user_id: int, instance_id: int) -> str:
    return f"{user_id}:{instance_id}"


def set_session_database(user_id: int, instance_id: int, db_name: str) -> None:
    with _session_db_lock:
        _session_db[_session_db_key(user_id, instance_id)] = db_name


def get_session_database(user_id: int | None, instance_id: int) -> str | None:
    if user_id is None:
        return None
    with _session_db_lock:
        return _session_db.get(_session_db_key(user_id, instance_id))


def resolve_effective_db_name(instance: DatabaseInstance, user_id: int | None = None) -> str:
    session_db = get_session_database(user_id, instance.id)
    if session_db is not None:
        return session_db
    return instance.db_name or ""


# ── 用户级事务会话（MySQL / PostgreSQL） ─────────────────────────────────────

_tx_sessions: dict[str, dict[str, Any]] = {}
_tx_lock = threading.Lock()

_COL_TYPE_RE = re.compile(r"^[a-zA-Z0-9_(),\s]+$")


def _tx_session_key(user_id: int, instance_id: int) -> str:
    return f"tx:{user_id}:{instance_id}"


def _get_tx_session(user_id: int | None, instance_id: int) -> dict[str, Any] | None:
    if user_id is None:
        return None
    _evict_idle_transactions()
    with _tx_lock:
        return _tx_sessions.get(_tx_session_key(user_id, instance_id))


def _touch_tx_session(user_id: int, instance_id: int) -> None:
    key = _tx_session_key(user_id, instance_id)
    with _tx_lock:
        entry = _tx_sessions.get(key)
        if entry:
            entry["last_used"] = time.time()


def _evict_idle_transactions() -> None:
    now = time.time()
    evicted: list[dict[str, Any]] = []
    with _tx_lock:
        if len(_tx_sessions) >= _TX_MAX_SESSIONS:
            ordered = sorted(
                _tx_sessions.items(),
                key=lambda item: item[1].get("last_used", item[1].get("started", now)),
            )
            for key, _entry in ordered[: max(0, len(_tx_sessions) - _TX_MAX_SESSIONS + 1)]:
                evicted.append(_tx_sessions.pop(key))
        stale_keys = [
            key
            for key, entry in list(_tx_sessions.items())
            if now - entry.get("last_used", entry.get("started", now)) > _TX_IDLE_SECONDS
        ]
        for key in stale_keys:
            evicted.append(_tx_sessions.pop(key))
    for entry in evicted:
        conn = entry.get("conn")
        try:
            if conn is not None:
                conn.rollback()
        except Exception:
            pass
        try:
            if conn is not None:
                conn.close()
        except Exception:
            pass
        logger.info("idle transaction evicted db_type=%s", entry.get("db_type"))


def get_transaction_status(user_id: int, instance_id: int) -> dict[str, bool]:
    return {"active": _get_tx_session(user_id, instance_id) is not None}


def begin_transaction(
    db: Session,
    instance: DatabaseInstance,
    *,
    user_id: int,
) -> dict[str, bool]:
    if instance.db_type not in ("mysql", "postgresql"):
        raise DatabaseError("该数据库类型不支持事务模式")
    key = _tx_session_key(user_id, instance.id)
    with _tx_lock:
        if key in _tx_sessions:
            raise DatabaseError("已有活跃事务，请先提交或回滚")
    db_name = resolve_effective_db_name(instance, user_id)
    user, password = _resolve_credential(db, instance.credential_id)
    extra = instance.extra_params or None
    check_database_host(instance.host, instance.port)
    if instance.db_type == "mysql":
        conn = _mysql_connect(instance.host, instance.port, user, password, db_name, extra)
        conn.autocommit(False)
    else:
        import psycopg2

        pg_kwargs: dict[str, Any] = {
            "host": instance.host,
            "port": instance.port,
            "user": user,
            "password": password,
            "dbname": db_name or "postgres",
            "connect_timeout": _connect_timeout(extra),
        }
        if (extra or {}).get("use_ssl"):
            pg_kwargs["sslmode"] = "require"
        conn = psycopg2.connect(**pg_kwargs)
        conn.autocommit = False
    with _tx_lock:
        _tx_sessions[key] = {
            "conn": conn,
            "db_type": instance.db_type,
            "started": time.time(),
            "last_used": time.time(),
        }
    return {"active": True}


def _close_tx_session(user_id: int, instance_id: int) -> dict[str, Any]:
    key = _tx_session_key(user_id, instance_id)
    with _tx_lock:
        entry = _tx_sessions.pop(key, None)
    if not entry:
        raise DatabaseError("没有活跃事务")
    return entry


def commit_transaction(user_id: int, instance_id: int) -> dict[str, bool]:
    entry = _close_tx_session(user_id, instance_id)
    conn = entry["conn"]
    try:
        conn.commit()
    finally:
        conn.close()
    return {"active": False}


def rollback_transaction(user_id: int, instance_id: int) -> dict[str, bool]:
    entry = _close_tx_session(user_id, instance_id)
    conn = entry["conn"]
    try:
        conn.rollback()
    finally:
        conn.close()
    return {"active": False}


_TX_PENDING_HINT = "（未提交，点「回滚」可恢复数据）"


def _begin_write_tx_if_needed(
    db: Session,
    instance: DatabaseInstance,
    *,
    user_id: int | None,
) -> dict[str, Any] | None:
    """确保 MySQL/PostgreSQL 写事务已开启。"""
    if user_id is None or instance.db_type not in ("mysql", "postgresql"):
        return None
    entry = _get_tx_session(user_id, instance.id)
    if entry:
        return entry
    begin_transaction(db, instance, user_id=user_id)
    return _get_tx_session(user_id, instance.id)


def _fetch_table_rows_from_conn(
    conn: Any,
    count_sql: str,
    data_sql: str,
    where_params: list[Any],
    page_size: int,
    offset: int,
) -> tuple[int, list[str], list[Any]]:
    with conn.cursor() as cur:
        cur.execute(count_sql, where_params)
        total = int(cur.fetchone()[0])
        cur.execute(data_sql, where_params + [page_size, offset])
        columns = [d[0] for d in cur.description] if cur.description else []
        raw_rows = cur.fetchall()
    return total, columns, raw_rows


def _execute_on_tx_conn(
    conn: Any,
    db_type: str,
    sql: str,
    *,
    user_id: int | None = None,
    instance_id: int | None = None,
    page: int = 1,
    page_size: int = DEFAULT_QUERY_PAGE_SIZE,
) -> dict[str, Any]:
    if user_id is not None and instance_id is not None:
        _touch_tx_session(user_id, instance_id)
    t0 = time.time()
    with conn.cursor() as cursor:
        query_type = _sql_first_keyword(sql)
        readonly_types = ("SELECT", "SHOW", "DESC", "DESCRIBE", "EXPLAIN", "WITH")
        if query_type in readonly_types:
            if query_type in ("SELECT", "WITH"):
                result = _execute_paginated_select(cursor, sql, page=page, page_size=page_size)
                result["duration_ms"] = int((time.time() - t0) * 1000)
                return result
            cursor.execute(sql)
            duration_ms = int((time.time() - t0) * 1000)
            return _select_result_from_cursor(
                cursor, duration_ms=duration_ms, page=1, page_size=page_size, paginated=False,
            )
        cursor.execute(sql)
        duration_ms = int((time.time() - t0) * 1000)
        affected = cursor.rowcount
        return {
            "success": True,
            "query_type": "dml",
            "affected_rows": affected,
            "duration_ms": duration_ms,
            "message": f"影响行数: {affected}{_TX_PENDING_HINT}",
            "in_transaction": True,
        }


def _normalize_sql_body(sql: str) -> str:
    return sql.strip().rstrip(";").strip()


def _sql_first_keyword(sql: str) -> str:
    from app.services.database_query_policy import _SQL_COMMENT_PREFIX, _strip_block_comments

    cleaned = _SQL_COMMENT_PREFIX.sub("", _normalize_sql_body(sql))
    cleaned = _strip_block_comments(cleaned)
    parts = cleaned.split(None, 1)
    return parts[0].upper() if parts else ""


def _build_wrapped_count_sql(sql: str) -> str:
    inner = _normalize_sql_body(sql)
    return f"SELECT COUNT(*) AS __ops_total__ FROM ({inner}) AS __ops_count__"


def _build_wrapped_page_sql(sql: str, limit: int, offset: int) -> str:
    inner = _normalize_sql_body(sql)
    return f"SELECT * FROM ({inner}) AS __ops_page__ LIMIT {int(limit)} OFFSET {int(offset)}"


_SIMPLE_SELECT_FORBIDDEN = (
    " JOIN ",
    " UNION ",
    " INTERSECT ",
    " EXCEPT ",
    " GROUP BY ",
    " HAVING ",
    " LIMIT ",
    " OFFSET ",
    " INTO ",
    " WITH ",
    "(SELECT",
    "( SELECT",
)
_SIMPLE_TABLE_SELECT_RE = re.compile(
    r"^SELECT\s+(?P<select>.+?)\s+FROM\s+"
    r"(?P<table>(?:`[^`]+`|[A-Za-z0-9_]+)(?:\.(?:`[^`]+`|[A-Za-z0-9_]+))?)"
    r"\s*(?P<suffix>.*)$",
    re.IGNORECASE | re.DOTALL,
)


def _sql_suffix_where_only(suffix: str) -> str:
    if not suffix:
        return ""
    upper = suffix.upper()
    order_idx = upper.find(" ORDER BY ")
    if order_idx >= 0:
        return suffix[:order_idx].strip()
    return suffix.strip()


def _parse_simple_table_select(sql: str) -> tuple[str, str, str] | None:
    """识别单表 SELECT（无 JOIN/子查询），用于直接 LIMIT/OFFSET 分页。"""
    from app.services.database_query_policy import _SQL_COMMENT_PREFIX, _strip_block_comments

    body = _strip_block_comments(_SQL_COMMENT_PREFIX.sub("", _normalize_sql_body(sql)))
    if not body.upper().startswith("SELECT"):
        return None
    upper = f" {body.upper()} "
    if any(token in upper for token in _SIMPLE_SELECT_FORBIDDEN):
        return None
    if upper.count(" FROM ") != 1:
        return None
    match = _SIMPLE_TABLE_SELECT_RE.match(body)
    if not match:
        return None
    suffix = (match.group("suffix") or "").strip()
    if suffix:
        suffix_upper = suffix.upper()
        if not (suffix_upper.startswith("WHERE ") or suffix_upper.startswith("ORDER BY ")):
            return None
        if re.search(r"\b(JOIN|UNION|GROUP\s+BY|HAVING|LIMIT|OFFSET)\b", suffix, re.IGNORECASE):
            return None
    select_clause = f"SELECT {match.group('select').strip()}"
    table_ref = match.group("table").strip()
    return select_clause, table_ref, suffix


def _execute_paginated_simple_table_select(
    cursor,
    *,
    select_clause: str,
    table_ref: str,
    suffix: str,
    page: int,
    page_size: int,
    skip_count: bool,
    t0: float,
) -> dict[str, Any]:
    """单表直查分页，与「表设计-数据」同源，避免子查询包装导致深分页卡顿。"""
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_QUERY_PAGE_SIZE))
    offset = (page - 1) * page_size
    total: int | None = None
    where_suffix = _sql_suffix_where_only(suffix)

    if not skip_count and page == 1:
        count_t0 = time.time()
        try:
            count_sql = f"SELECT COUNT(*) FROM {table_ref}"
            if where_suffix:
                count_sql += f" {where_suffix}"
            cursor.execute(count_sql)
            count_row = cursor.fetchone()
            total = int(count_row[0]) if count_row else 0
            if time.time() - count_t0 > COUNT_QUERY_TIMEOUT_SEC:
                total = None
        except Exception:
            total = None

    data_sql = f"{select_clause} FROM {table_ref}"
    if suffix:
        data_sql += f" {suffix}"
    data_sql += f" LIMIT {int(page_size)} OFFSET {int(offset)}"
    cursor.execute(data_sql)
    duration_ms = int((time.time() - t0) * 1000)
    return _select_result_from_cursor(
        cursor,
        duration_ms=duration_ms,
        page=page,
        page_size=page_size,
        total=total,
        paginated=True,
    )


def _select_result_from_cursor(
    cursor,
    *,
    duration_ms: int,
    page: int = 1,
    page_size: int = DEFAULT_QUERY_PAGE_SIZE,
    total: int | None = None,
    paginated: bool = False,
) -> dict[str, Any]:
    columns = [desc[0] for desc in cursor.description] if cursor.description else []
    rows = [list(row) for row in cursor.fetchall()]
    return {
        "success": True,
        "query_type": "select",
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "total": total if total is not None else (len(rows) if not paginated else None),
        "page": page,
        "page_size": page_size,
        "paginated": paginated,
        "duration_ms": duration_ms,
    }


def _execute_paginated_select(
    cursor,
    sql: str,
    *,
    page: int,
    page_size: int,
    skip_count: bool = False,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, MAX_QUERY_PAGE_SIZE))
    offset = (page - 1) * page_size
    t0 = time.time()

    if _sql_first_keyword(sql) not in ("SELECT", "WITH"):
        cursor.execute(sql)
        duration_ms = int((time.time() - t0) * 1000)
        return _select_result_from_cursor(
            cursor, duration_ms=duration_ms, page=1, page_size=page_size, paginated=False,
        )

    simple = _parse_simple_table_select(sql)
    if simple:
        select_clause, table_ref, suffix = simple
        return _execute_paginated_simple_table_select(
            cursor,
            select_clause=select_clause,
            table_ref=table_ref,
            suffix=suffix,
            page=page,
            page_size=page_size,
            skip_count=skip_count,
            t0=t0,
        )

    total: int | None = None
    if skip_count or page > 1:
        total = None
    else:
        count_t0 = time.time()
        try:
            cursor.execute(_build_wrapped_count_sql(sql))
            count_row = cursor.fetchone()
            total = int(count_row[0]) if count_row else 0
            if time.time() - count_t0 > COUNT_QUERY_TIMEOUT_SEC:
                total = None
        except Exception:
            total = None

    if total is None and page == 1 and not skip_count:
        cursor.execute(sql)
        duration_ms = int((time.time() - t0) * 1000)
        rows = [list(row) for row in cursor.fetchmany(MAX_QUERY_PAGE_SIZE)]
        return {
            "success": True,
            "query_type": "select",
            "columns": [desc[0] for desc in cursor.description] if cursor.description else [],
            "rows": rows,
            "row_count": len(rows),
            "total": len(rows),
            "page": 1,
            "page_size": page_size,
            "paginated": False,
            "duration_ms": duration_ms,
        }

    cursor.execute(_build_wrapped_page_sql(sql, page_size, offset))
    duration_ms = int((time.time() - t0) * 1000)
    return _select_result_from_cursor(
        cursor,
        duration_ms=duration_ms,
        page=page,
        page_size=page_size,
        total=total,
        paginated=True,
    )


# ── 凭据解析 ────────────────────────────────────────────────────────────────


def _validate_identifier(name: str, *, label: str = "标识符") -> str:
    """校验表名/库名，防止 SQL 注入。"""
    if not name or not _IDENTIFIER_RE.match(name):
        raise DatabaseError(f"无效的{label}: {name!r}")
    return name


def validate_identifier(name: str, *, label: str = "标识符") -> str:
    """校验表名/库名，防止 SQL 注入（公开接口）。"""
    return _validate_identifier(name, label=label)


def _pg_schema(instance: DatabaseInstance) -> str:
    schema = (instance.extra_params or {}).get("pg_schema") or "public"
    return _validate_identifier(str(schema), label="Schema")


def _connect_timeout(extra: dict[str, Any] | None) -> int:
    try:
        return max(1, min(int((extra or {}).get("connect_timeout", 10)), 120))
    except (TypeError, ValueError):
        return 10


def _resolve_credential(db: Session, credential_id: int | None) -> tuple[str, str]:
    """解析数据库连接凭据，返回 (user, password)。"""
    if not credential_id:
        return ("", "")
    cred = db.query(Credential).filter(Credential.id == credential_id).first()
    if not cred:
        raise DatabaseError(f"凭据 {credential_id} 不存在")
    username = cred.username or ""
    password = decrypt_secret(cred.encrypted_payload) if cred.encrypted_payload else ""
    return (username, password)


# ── MongoDB 统一客户端 ──────────────────────────────────────────────────────


def _pool_key_mongo(credential_id: int | None, user: str, host: str, port: int, db_name: str) -> str:
    return f"mongo:{credential_id or 0}:{user}@{host}:{port}/{db_name}"


def _get_mongodb_client(
    instance: DatabaseInstance,
    db: Session,
    *,
    user_id: int | None = None,
) -> tuple[Any, str | None]:
    """从连接池获取 MongoDB 客户端并返回 (client, db_name)。"""
    from pymongo import MongoClient

    check_database_host(instance.host, instance.port)
    user, password = _resolve_credential(db, instance.credential_id)
    db_name = resolve_effective_db_name(instance, user_id)
    pool_key = _pool_key_mongo(instance.credential_id, user, instance.host, instance.port, db_name)
    client: MongoClient | None = _pool_get_client(pool_key)
    if client is None:
        timeout_ms = _connect_timeout(instance.extra_params) * 1000
        if user:
            uri = f"mongodb://{user}:{password}@{instance.host}:{instance.port}/{db_name}"
        else:
            uri = f"mongodb://{instance.host}:{instance.port}/{db_name}"
        client = MongoClient(uri, serverSelectionTimeoutMS=timeout_ms, connectTimeoutMS=timeout_ms)
        _pool_put_client(pool_key, client)
    return client, db_name


# ── 各引擎实现 ──────────────────────────────────────────────────────────────


def _mysql_use_ssl(extra: dict[str, Any] | None) -> bool:
    return bool((extra or {}).get("use_ssl"))


def _pool_key_mysql(
    credential_id: int | None,
    user: str,
    host: str,
    port: int,
    db_name: str,
    extra: dict[str, Any] | None = None,
) -> str:
    ssl_tag = "ssl" if _mysql_use_ssl(extra) else "plain"
    return f"mysql:{credential_id or 0}:{user}@{host}:{port}/{db_name}:{ssl_tag}"


def _mysql_connect(
    host: str,
    port: int,
    user: str,
    password: str,
    db_name: str,
    extra: dict[str, Any] | None,
):
    import pymysql

    kwargs: dict[str, Any] = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "database": db_name or None,
        "charset": "utf8mb4",
        "connect_timeout": _connect_timeout(extra),
        "read_timeout": 30,
        "write_timeout": 30,
    }
    if _mysql_use_ssl(extra):
        import ssl as ssl_module

        ctx = ssl_module.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl_module.CERT_NONE
        kwargs["ssl"] = ctx
    return pymysql.connect(**kwargs)


def _is_mysql_connection_error(exc: BaseException) -> bool:
    import pymysql

    if isinstance(exc, (pymysql.err.OperationalError, pymysql.err.InterfaceError)):
        return True
    text = str(exc).lower()
    return any(
        token in text
        for token in ("gone away", "bad_length", "ssl", "lost connection", "closed connection")
    )


def _run_mysql_with_retry(
    pool_key: str,
    host: str,
    port: int,
    user: str,
    password: str,
    db_name: str,
    extra: dict[str, Any] | None,
    operation,
):
    last_exc: Exception | None = None
    factory = lambda: _mysql_connect(host, port, user, password, db_name, extra)
    for attempt in range(2):
        try:
            with lease_connection(pool_key, factory, ping=_mysql_ping) as conn:
                return operation(conn)
        except Exception as exc:
            last_exc = exc
            pool_remove(pool_key)
            if attempt == 0 and _is_mysql_connection_error(exc):
                continue
            if _mysql_use_ssl(extra) and "ssl" in str(exc).lower():
                raise DatabaseError(
                    "MySQL SSL 连接失败，请确认目标库是否启用 SSL，或关闭实例高级参数中的「启用 SSL」"
                ) from exc
            raise DatabaseError(str(exc)) from exc
    if last_exc is not None:
        raise DatabaseError(str(last_exc)) from last_exc
    raise DatabaseError("MySQL 连接失败")


def _mysql_ping(conn) -> None:
    conn.ping(reconnect=True)


def _mysql_cursor_session(conn) -> None:
    """设置会话级超时（MariaDB / 部分 MySQL 支持，不支持则忽略）。"""
    try:
        with conn.cursor() as cursor:
            cursor.execute("SET max_execution_time = 30000")
    except Exception:
        pass


def _query_mysql(
    host: str,
    port: int,
    db_name: str,
    user: str,
    password: str,
    sql: str,
    extra: dict[str, Any] | None,
    *,
    credential_id: int | None = None,
    page: int = 1,
    page_size: int = DEFAULT_QUERY_PAGE_SIZE,
) -> dict[str, Any]:
    pool_key = _pool_key_mysql(credential_id, user, host, port, db_name, extra)

    def _execute(conn):
        with conn.cursor() as cursor:
            _mysql_cursor_session(conn)
            t0 = time.time()
            query_type = _sql_first_keyword(sql)
            if query_type in ("SELECT", "WITH"):
                result = _execute_paginated_select(
                    cursor, sql, page=page, page_size=page_size,
                )
                conn.commit()
                return result
            cursor.execute(sql)
            duration_ms = int((time.time() - t0) * 1000)

            if query_type in ("SHOW", "DESC", "DESCRIBE", "EXPLAIN"):
                result = _select_result_from_cursor(
                    cursor, duration_ms=duration_ms, page=1, page_size=page_size, paginated=False,
                )
                conn.commit()
                return result
            conn.commit()
            affected = cursor.rowcount
            return {
                "success": True,
                "query_type": "dml",
                "affected_rows": affected,
                "duration_ms": duration_ms,
                "message": f"影响行数: {affected}",
            }

    return _run_mysql_with_retry(
        pool_key, host, port, user, password, db_name, extra, _execute,
    )


def _pg_connect(host, port, user, password, db_name, extra):
    import psycopg2

    pg_kwargs: dict[str, Any] = {
        "host": host,
        "port": port,
        "user": user,
        "password": password,
        "dbname": db_name or "postgres",
        "connect_timeout": _connect_timeout(extra),
        "options": "-c statement_timeout=30000",
    }
    if (extra or {}).get("use_ssl"):
        pg_kwargs["sslmode"] = "require"
    return psycopg2.connect(**pg_kwargs)


def _pg_ping(conn) -> None:
    if getattr(conn, "closed", 0):
        raise DatabaseError("PostgreSQL 连接已关闭")


def _run_pg_lease(
    pool_key: str,
    host: str,
    port: int,
    user: str,
    password: str,
    db_name: str,
    extra: dict[str, Any] | None,
    operation,
):
    factory = lambda: _pg_connect(host, port, user, password, db_name, extra)
    with lease_connection(pool_key, factory, ping=_pg_ping) as conn:
        return operation(conn)


def _pool_key_pg(credential_id: int | None, user: str, host: str, port: int, db_name: str) -> str:
    return f"pg:{credential_id or 0}:{user}@{host}:{port}/{db_name}"


def _query_postgresql(
    host: str,
    port: int,
    db_name: str,
    user: str,
    password: str,
    sql: str,
    extra: dict[str, Any] | None,
    *,
    credential_id: int | None = None,
    page: int = 1,
    page_size: int = DEFAULT_QUERY_PAGE_SIZE,
) -> dict[str, Any]:
    pool_key = _pool_key_pg(credential_id, user, host, port, db_name)
    factory = lambda: _pg_connect(host, port, user, password, db_name, extra)
    try:
        with lease_connection(pool_key, factory) as conn:
            with conn.cursor() as cur:
                t0 = time.time()
                query_type = _sql_first_keyword(sql)
                if query_type in ("SELECT", "WITH"):
                    result = _execute_paginated_select(cur, sql, page=page, page_size=page_size)
                    conn.commit()
                    return result
                cur.execute(sql)
                duration_ms = int((time.time() - t0) * 1000)

                if query_type in ("SHOW", "DESC", "DESCRIBE", "EXPLAIN"):
                    result = _select_result_from_cursor(
                        cur, duration_ms=duration_ms, page=1, page_size=page_size, paginated=False,
                    )
                    conn.commit()
                    return result
                conn.commit()
                affected = cur.rowcount
                return {
                    "success": True,
                    "query_type": "dml",
                    "affected_rows": affected or 0,
                    "duration_ms": duration_ms,
                    "message": f"影响行数: {affected or 0}",
                }
    except Exception:
        pool_remove(pool_key)
        raise


def _query_redis(
    host: str,
    port: int,
    db_name: str,
    user: str,
    password: str,
    sql: str,
    extra: dict[str, Any] | None,
    *,
    credential_id: int | None = None,
) -> dict[str, Any]:
    import redis as redis_mod

    pool_key = f"redis:{credential_id or 0}:{user}@{host}:{port}/{db_name}"
    r: redis_mod.Redis | None = _pool_get_client(pool_key)
    if r is None:
        r = redis_mod.Redis(
            host=host,
            port=port,
            password=password or None,
            db=int(db_name) if db_name else 0,
            socket_connect_timeout=_connect_timeout(extra),
            socket_timeout=30,
        )
        _pool_put_client(pool_key, r)

    try:
        r.ping()
        parts = sql.strip().split(None, 1)
        cmd = parts[0].upper() if parts else ""
        args = parts[1] if len(parts) > 1 else ""
        t0 = time.time()
        result = r.execute_command(cmd, *args.split()) if args else r.execute_command(cmd)
        duration_ms = int((time.time() - t0) * 1000)
        return {
            "success": True,
            "query_type": "dml",
            "message": str(result),
            "duration_ms": duration_ms,
        }
    except Exception:
        _pool_remove_client(pool_key)
        raise


def _query_mongodb(
    host: str,
    port: int,
    db_name: str,
    user: str,
    password: str,
    sql: str,
    extra: dict[str, Any] | None,
    *,
    credential_id: int | None = None,
) -> dict[str, Any]:
    from pymongo import MongoClient

    pool_key = _pool_key_mongo(credential_id, user, host, port, db_name)
    client: MongoClient | None = _pool_get_client(pool_key)
    if client is None:
        timeout_ms = _connect_timeout(extra) * 1000
        if user:
            uri = f"mongodb://{user}:{password}@{host}:{port}/{db_name}"
        else:
            uri = f"mongodb://{host}:{port}/{db_name}"
        client = MongoClient(uri, serverSelectionTimeoutMS=timeout_ms, connectTimeoutMS=timeout_ms)
        _pool_put_client(pool_key, client)

    try:
        db = client[db_name] if db_name else client.get_default_database()
        parts = sql.strip().split(None, 1)
        cmd = parts[0].upper() if parts else ""
        args = parts[1] if len(parts) > 1 else ""

        t0 = time.time()
        if cmd == "PING":
            client.admin.command("ping")
            duration_ms = int((time.time() - t0) * 1000)
            return {
                "success": True,
                "query_type": "select",
                "columns": ["result"],
                "rows": [["PONG"]],
                "row_count": 1,
                "duration_ms": duration_ms,
            }
        if cmd == "FIND":
            import json as _json

            collection_name, query_str = (args.split(None, 1) + ["{}"])[:2]
            query = _json.loads(query_str) if query_str.strip() else {}
            cursor = db[collection_name].find(query).limit(1000)
            rows = [doc for doc in cursor]
            duration_ms = int((time.time() - t0) * 1000)
            return {
                "success": True,
                "query_type": "select",
                "columns": list(rows[0].keys()) if rows else [],
                "rows": [list(r.values()) for r in rows],
                "row_count": len(rows),
                "duration_ms": duration_ms,
            }
        else:
            result = db.command(sql.strip())
            duration_ms = int((time.time() - t0) * 1000)
            return {
                "success": True,
                "query_type": "dml",
                "message": str(result),
                "duration_ms": duration_ms,
            }
    except Exception:
        _pool_remove_client(pool_key)
        raise


QUERY_HANDLERS = {
    "mysql": _query_mysql,
    "postgresql": _query_postgresql,
    "redis": _query_redis,
    "mongodb": _query_mongodb,
}


# ── 公开函数 ────────────────────────────────────────────────────────────────


def _ensure_write_transaction(
    db: Session,
    instance: DatabaseInstance,
    sql: str,
    *,
    user_id: int | None,
) -> None:
    """增删改语句自动开启事务（MySQL/PostgreSQL），避免逐条自动提交。"""
    if user_id is None or instance.db_type not in ("mysql", "postgresql"):
        return
    if _get_tx_session(user_id, instance.id):
        return
    from app.services.database_query_policy import is_dml_write_query

    if not is_dml_write_query(sql, instance.db_type):
        return
    _begin_write_tx_if_needed(db, instance, user_id=user_id)


def execute_query(
    db: Session,
    instance: DatabaseInstance,
    sql: str,
    *,
    user_id: int | None = None,
    page: int = 1,
    page_size: int = DEFAULT_QUERY_PAGE_SIZE,
    db_name_override: str | None = None,
) -> dict[str, Any]:
    """在指定数据库实例上执行 SQL，返回标准化结果。"""
    if instance.db_type not in QUERY_HANDLERS:
        raise DatabaseError(f"不支持的数据库类型: {instance.db_type}")

    check_database_host(instance.host, instance.port)

    db_name = db_name_override or resolve_effective_db_name(instance, user_id)
    user, password = _resolve_credential(db, instance.credential_id)
    _ensure_write_transaction(db, instance, sql, user_id=user_id)
    with acquire_query_slot(instance.id, user_id):
        tx_entry = _get_tx_session(user_id, instance.id)
        if tx_entry:
            t0 = time.time()
            try:
                result = _execute_on_tx_conn(
                    tx_entry["conn"],
                    instance.db_type,
                    sql,
                    user_id=user_id,
                    instance_id=instance.id,
                    page=page,
                    page_size=page_size,
                )
                elapsed = time.time() - t0
                if elapsed > SLOW_QUERY_THRESHOLD:
                    logger.warning(
                        "慢查询 [%.2fs] db_type=%s host=%s db=%s sql_preview=%s (tx)",
                        elapsed, instance.db_type, instance.host, db_name, sql[:200],
                    )
                return result
            except DatabaseError:
                raise
            except Exception as exc:
                raise DatabaseError(str(exc)) from exc

        handler = QUERY_HANDLERS[instance.db_type]
        t0 = time.time()
        try:
            handler_kwargs: dict[str, Any] = {
                "host": instance.host,
                "port": instance.port,
                "db_name": db_name,
                "user": user,
                "password": password,
                "sql": sql,
                "extra": instance.extra_params or None,
                "credential_id": instance.credential_id,
            }
            if instance.db_type in ("mysql", "postgresql"):
                handler_kwargs["page"] = page
                handler_kwargs["page_size"] = page_size
            result = handler(**handler_kwargs)
            elapsed = time.time() - t0
            if elapsed > SLOW_QUERY_THRESHOLD:
                logger.warning(
                    "慢查询 [%.2fs] db_type=%s host=%s db=%s sql_preview=%s",
                    elapsed,
                    instance.db_type,
                    instance.host,
                    db_name,
                    sql[:200],
                )
            return result
        except DatabaseError:
            raise
        except Exception as exc:
            raise DatabaseError(str(exc)) from exc


def probe_instance(
    db: Session,
    instance: DatabaseInstance,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """测试数据库实例连通性。"""
    probe_sql = {
        "redis": "PING",
        "mongodb": "PING",
    }.get(instance.db_type, "SELECT 1")
    try:
        result = execute_query(db, instance, probe_sql, user_id=user_id)
        return {"is_alive": True, "error": None, "duration_ms": result.get("duration_ms", 0)}
    except DatabaseError as exc:
        return {"is_alive": False, "error": str(exc), "duration_ms": 0}
    except Exception as exc:
        return {"is_alive": False, "error": str(exc), "duration_ms": 0}


def list_databases(
    db: Session,
    instance: DatabaseInstance,
    *,
    user_id: int | None = None,
) -> list[str]:
    """获取数据库/模式列表。"""
    if instance.db_type == "mysql":
        result = execute_query(db, instance, "SHOW DATABASES", user_id=user_id)
        return [row[0] for row in result.get("rows", [])]
    elif instance.db_type == "postgresql":
        result = execute_query(db, instance,
            "SELECT datname FROM pg_catalog.pg_database WHERE datistemplate = false",
            user_id=user_id)
        return [row[0] for row in result.get("rows", [])]
    elif instance.db_type == "mongodb":
        client, _ = _get_mongodb_client(instance, db, user_id=user_id)
        return sorted(client.list_database_names())
    return []


def list_tables(
    db: Session,
    instance: DatabaseInstance,
    *,
    user_id: int | None = None,
) -> list[str]:
    """获取数据库的表/集合列表。"""
    if instance.db_type == "mysql":
        result = execute_query(db, instance, "SHOW TABLES", user_id=user_id)
        return [row[0] for row in result.get("rows", [])]
    elif instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        result = execute_query(
            db,
            instance,
            f"SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname = '{schema}' ORDER BY tablename",
            user_id=user_id,
        )
        return [row[0] for row in result.get("rows", [])]
    elif instance.db_type == "redis":
        return []
    elif instance.db_type == "mongodb":
        client, db_name = _get_mongodb_client(instance, db, user_id=user_id)
        db_ = client[db_name] if db_name else client.get_default_database()
        return sorted(db_.list_collection_names())
    return []


def get_table_structure(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    *,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """获取表结构信息（列名、类型、是否可空、默认值、主键）。"""
    safe_table = _validate_identifier(table_name, label="表名")
    db_name = resolve_effective_db_name(instance, user_id)
    if instance.db_type == "mysql":
        result = execute_query(db, instance, f"SHOW COLUMNS FROM `{safe_table}`", user_id=user_id)
        columns = []
        for row in result.get("rows", []):
            columns.append({
                "name": row[0],
                "type": row[1],
                "nullable": row[2] == "YES",
                "default": row[4],
                "extra": row[5],
            })
        return columns
    elif instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        sql = (
            "SELECT column_name, data_type, is_nullable, column_default, "
            "  character_maximum_length "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s "
            "ORDER BY ordinal_position"
        )
        import psycopg2

        user, password = _resolve_credential(db, instance.credential_id)
        extra = instance.extra_params or None
        pool_key = _pool_key_pg(instance.credential_id, user, instance.host, instance.port, db_name)

        def _fetch_columns(conn):
            with conn.cursor() as cur:
                cur.execute(sql, (schema, safe_table))
                columns = []
                for row in cur.fetchall():
                    columns.append({
                        "name": row[0],
                        "type": row[1],
                        "nullable": row[2] == "YES",
                        "default": row[3],
                        "extra": f"max_length={row[4]}" if row[4] else "",
                    })
                return columns

        return _run_pg_lease(
            pool_key, instance.host, instance.port, user, password, db_name, extra, _fetch_columns,
        )
    elif instance.db_type == "mongodb":
        client, db_name = _get_mongodb_client(instance, db, user_id=user_id)
        db_ = client[db_name] if db_name else client.get_default_database()
        coll = db_[safe_table]
        sample = coll.find_one()
        if not sample:
            return []
        return [
            {"name": k, "type": type(v).__name__, "nullable": v is None, "default": None, "extra": ""}
            for k, v in sample.items()
        ]
    return []


def kill_query(
    db: Session,
    instance: DatabaseInstance,
    query_id: int | str,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """终止指定数据库实例上的查询。"""
    if instance.db_type == "mysql":
        execute_query(db, instance, f"KILL QUERY {int(query_id)}", user_id=user_id)
        return {"message": f"已终止查询 {query_id}", "success": True}
    elif instance.db_type == "postgresql":
        execute_query(db, instance, f"SELECT pg_cancel_backend({int(query_id)})", user_id=user_id)
        return {"message": f"已取消查询 {query_id}", "success": True}
    elif instance.db_type == "mongodb":
        if not isinstance(query_id, str) or not query_id.strip():
            raise DatabaseError("MongoDB 终止操作需要提供 op id 字符串")
        op_id = query_id.strip()
        if not re.fullmatch(r"[a-fA-F0-9]{24}", op_id):
            raise DatabaseError("无效的 MongoDB op id")
        import json as _json

        cmd_doc = _json.dumps({"killOp": 1, "op": op_id})
        execute_query(db, instance, cmd_doc, user_id=user_id)
        return {"message": f"已终止操作 {op_id}", "success": True}
    raise DatabaseError(f"不支持的数据库类型: {instance.db_type}")


def invalidate_instance_pool(
    instance: DatabaseInstance,
    db: Session,
    *,
    db_name: str | None = None,
) -> None:
    """实例连接参数变更后，清除对应连接池条目。"""
    try:
        user, _ = _resolve_credential(db, instance.credential_id)
    except DatabaseError:
        user = ""
    cid = instance.credential_id
    host, port = instance.host, instance.port
    effective_db = db_name if db_name is not None else instance.db_name
    extra = instance.extra_params or None
    prefixes = {
        "mysql": _pool_key_mysql(cid, user, host, port, effective_db, extra),
        "postgresql": _pool_key_pg(cid, user, host, port, effective_db),
        "redis": f"redis:{cid or 0}:{user}@{host}:{port}/{effective_db}",
        "mongodb": _pool_key_mongo(cid, user, host, port, effective_db),
    }
    key = prefixes.get(instance.db_type)
    if not key:
        return
    if instance.db_type in ("redis", "mongodb"):
        _pool_remove_client(key)
    else:
        pool_remove(key)


# ── 表数据浏览 / 编辑 ───────────────────────────────────────────────────────


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (list, dict)):
        return value
    return str(value)


def _validate_columns(names: list[str]) -> list[str]:
    return [_validate_identifier(n, label="列名") for n in names]


def _qualified_table(instance: DatabaseInstance, table_name: str) -> str:
    safe = _validate_identifier(table_name, label="表名")
    if instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        return f'"{schema}"."{safe}"'
    if instance.db_type == "mysql":
        return f"`{safe}`"
    return safe


def get_table_primary_keys(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    *,
    user_id: int | None = None,
) -> list[str]:
    """获取表主键列名列表。"""
    safe_table = _validate_identifier(table_name, label="表名")
    db_name = resolve_effective_db_name(instance, user_id)
    if instance.db_type == "mysql":
        result = execute_query(
            db,
            instance,
            "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = "
            f"'{safe_table}' AND CONSTRAINT_NAME = 'PRIMARY' "
            "ORDER BY ORDINAL_POSITION",
            user_id=user_id,
        )
        return [row[0] for row in result.get("rows", [])]
    if instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        import psycopg2

        user, password = _resolve_credential(db, instance.credential_id)
        extra = instance.extra_params or None
        pool_key = _pool_key_pg(instance.credential_id, user, instance.host, instance.port, db_name)
        sql = (
            "SELECT kcu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "  ON tc.constraint_name = kcu.constraint_name "
            "  AND tc.table_schema = kcu.table_schema "
            "WHERE tc.constraint_type = 'PRIMARY KEY' "
            "  AND tc.table_schema = %s AND tc.table_name = %s "
            "ORDER BY kcu.ordinal_position"
        )

        def _fetch_pk(conn):
            with conn.cursor() as cur:
                cur.execute(sql, (schema, safe_table))
                return [row[0] for row in cur.fetchall()]

        return _run_pg_lease(
            pool_key, instance.host, instance.port, user, password, db_name, extra, _fetch_pk,
        )
    if instance.db_type == "mongodb":
        return ["_id"]
    return []


def _quote_column(instance: DatabaseInstance, col: str) -> str:
    safe = _validate_identifier(col, label="列名")
    if instance.db_type == "postgresql":
        return f'"{safe}"'
    if instance.db_type == "mysql":
        return f"`{safe}`"
    return safe


_FILTER_OPS = frozenset({"eq", "ne", "like", "starts", "ends", "gt", "lt", "gte", "lte", "null", "notnull"})


def _build_sql_filters(instance: DatabaseInstance, filters: list[dict[str, Any]] | None) -> tuple[str, list[Any]]:
    if not filters:
        return "", []
    parts: list[str] = []
    params: list[Any] = []
    for raw in filters:
        col = _validate_identifier(str(raw.get("column", "")), label="列名")
        op = str(raw.get("op", "eq")).lower()
        if op not in _FILTER_OPS:
            raise DatabaseError(f"不支持的过滤操作: {op}")
        qc = _quote_column(instance, col)
        val = raw.get("value")
        if op == "null":
            parts.append(f"{qc} IS NULL")
        elif op == "notnull":
            parts.append(f"{qc} IS NOT NULL")
        elif op == "eq":
            parts.append(f"{qc} = %s")
            params.append(val)
        elif op == "ne":
            parts.append(f"{qc} <> %s")
            params.append(val)
        elif op == "like":
            parts.append(f"{qc} LIKE %s")
            params.append(f"%{val}%")
        elif op == "starts":
            parts.append(f"{qc} LIKE %s")
            params.append(f"{val}%")
        elif op == "ends":
            parts.append(f"{qc} LIKE %s")
            params.append(f"%{val}")
        elif op in ("gt", "lt", "gte", "lte"):
            sym = {"gt": ">", "lt": "<", "gte": ">=", "lte": "<="}[op]
            parts.append(f"{qc} {sym} %s")
            params.append(val)
    if not parts:
        return "", []
    return " WHERE " + " AND ".join(parts), params


def _build_mongo_filters(filters: list[dict[str, Any]] | None) -> dict[str, Any]:
    if not filters:
        return {}
    q: dict[str, Any] = {}
    for raw in filters:
        col = _validate_identifier(str(raw.get("column", "")), label="列名")
        op = str(raw.get("op", "eq")).lower()
        val = raw.get("value")
        if op == "null":
            q[col] = None
        elif op == "notnull":
            q[col] = {"$ne": None}
        elif op == "eq":
            q[col] = val
        elif op == "ne":
            q[col] = {"$ne": val}
        elif op in ("like", "starts", "ends"):
            pattern = val
            if op == "like":
                pattern = f".*{val}.*"
            elif op == "starts":
                pattern = f"^{val}.*"
            else:
                pattern = f".*{val}$"
            q[col] = {"$regex": pattern, "$options": "i"}
        elif op == "gt":
            q[col] = {"$gt": val}
        elif op == "lt":
            q[col] = {"$lt": val}
        elif op == "gte":
            q[col] = {"$gte": val}
        elif op == "lte":
            q[col] = {"$lte": val}
    return q


def _sql_order_clause(instance: DatabaseInstance, sort_by: str | None, sort_dir: str) -> str:
    if not sort_by:
        return ""
    col = _quote_column(instance, sort_by)
    direction = "DESC" if sort_dir.lower() == "desc" else "ASC"
    return f" ORDER BY {col} {direction}"


def fetch_table_data(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    *,
    page: int = 1,
    page_size: int = DEFAULT_QUERY_PAGE_SIZE,
    sort_by: str | None = None,
    sort_dir: str = "asc",
    filters: list[dict[str, Any]] | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    """分页获取表数据，支持列筛选与排序。"""
    if instance.db_type not in ("mysql", "postgresql", "mongodb"):
        raise DatabaseError(f"不支持表数据预览: {instance.db_type}")

    db_name = resolve_effective_db_name(instance, user_id)
    page_size = max(1, min(page_size, MAX_QUERY_PAGE_SIZE))
    page = max(1, page)
    offset = (page - 1) * page_size
    primary_keys = get_table_primary_keys(db, instance, table_name, user_id=user_id)
    qtable = _qualified_table(instance, table_name)
    where_sql, where_params = _build_sql_filters(instance, filters)
    order_sql = _sql_order_clause(instance, sort_by, sort_dir)

    if instance.db_type == "mysql":
        count_sql = f"SELECT COUNT(*) FROM {qtable}{where_sql}"
        data_sql = f"SELECT * FROM {qtable}{where_sql}{order_sql} LIMIT %s OFFSET %s"
        user, password = _resolve_credential(db, instance.credential_id)
        extra = instance.extra_params or None
        pool_key = _pool_key_mysql(instance.credential_id, user, instance.host, instance.port, db_name, extra)

        tx_entry = _get_tx_session(user_id, instance.id) if user_id else None
        if tx_entry:
            total, columns, raw_rows = _fetch_table_rows_from_conn(
                tx_entry["conn"], count_sql, data_sql, where_params, page_size, offset,
            )
        else:
            def _fetch(conn):
                return _fetch_table_rows_from_conn(
                    conn, count_sql, data_sql, where_params, page_size, offset,
                )

            try:
                total, columns, raw_rows = _run_mysql_with_retry(
                    pool_key,
                    instance.host,
                    instance.port,
                    user,
                    password,
                    db_name,
                    extra,
                    _fetch,
                )
            except DatabaseError:
                raise
        rows = [{columns[i]: _json_safe(row[i]) for i in range(len(columns))} for row in raw_rows]
        return {
            "columns": columns,
            "rows": rows,
            "primary_keys": primary_keys,
            "total": total,
            "page": page,
            "page_size": page_size,
            "editable": bool(primary_keys),
            "insertable": True,
            "in_transaction": tx_entry is not None,
        }

    if instance.db_type == "postgresql":
        import psycopg2

        count_sql = f"SELECT COUNT(*) FROM {qtable}{where_sql}"
        data_sql = f"SELECT * FROM {qtable}{where_sql}{order_sql} LIMIT %s OFFSET %s"
        user, password = _resolve_credential(db, instance.credential_id)
        extra = instance.extra_params or None
        tx_entry = _get_tx_session(user_id, instance.id) if user_id else None
        if tx_entry:
            total, columns, raw_rows = _fetch_table_rows_from_conn(
                tx_entry["conn"], count_sql, data_sql, where_params, page_size, offset,
            )
        else:
            pool_key = _pool_key_pg(instance.credential_id, user, instance.host, instance.port, db_name)

            def _fetch(conn):
                return _fetch_table_rows_from_conn(
                    conn, count_sql, data_sql, where_params, page_size, offset,
                )

            try:
                total, columns, raw_rows = _run_pg_lease(
                    pool_key,
                    instance.host,
                    instance.port,
                    user,
                    password,
                    db_name,
                    extra,
                    _fetch,
                )
            except Exception as exc:
                raise DatabaseError(str(exc)) from exc
        rows = [{columns[i]: _json_safe(row[i]) for i in range(len(columns))} for row in raw_rows]
        return {
            "columns": columns,
            "rows": rows,
            "primary_keys": primary_keys,
            "total": total,
            "page": page,
            "page_size": page_size,
            "editable": bool(primary_keys),
            "insertable": True,
            "in_transaction": tx_entry is not None,
        }

    # MongoDB
    client, db_name = _get_mongodb_client(instance, db, user_id=user_id)
    db_ = client[db_name] if db_name else client.get_default_database()
    coll = db_[_validate_identifier(table_name, label="表名")]
    mongo_filter = _build_mongo_filters(filters)
    total = coll.count_documents(mongo_filter)
    cursor = coll.find(mongo_filter)
    if sort_by:
        direction = -1 if sort_dir.lower() == "desc" else 1
        cursor = cursor.sort(_validate_identifier(sort_by, label="列名"), direction)
    docs = list(cursor.skip(offset).limit(page_size))
    columns: list[str] = []
    for doc in docs:
        for k in doc:
            if k not in columns:
                columns.append(k)
    if "_id" in columns:
        columns.remove("_id")
        columns.insert(0, "_id")
    rows = [{k: _json_safe(doc.get(k)) for k in columns if k in doc} for doc in docs]
    return {
        "columns": columns,
        "rows": rows,
        "primary_keys": primary_keys,
        "total": total,
        "page": page,
        "page_size": page_size,
        "editable": True,
        "insertable": True,
    }


def _build_pk_where(instance: DatabaseInstance, primary_key: dict[str, Any]) -> tuple[str, list[Any]]:
    if not primary_key:
        raise DatabaseError("缺少主键信息")
    cols = _validate_columns(list(primary_key.keys()))
    params = list(primary_key.values())
    if instance.db_type == "mysql":
        where = " AND ".join(f"`{c}`=%s" for c in cols)
        return where, params
    if instance.db_type == "postgresql":
        where = " AND ".join(f'"{c}"=%s' for c in cols)
        return where, params
    raise DatabaseError("不支持的数据库类型")


def update_table_row(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    primary_key: dict[str, Any],
    changes: dict[str, Any],
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """按主键更新单行。"""
    if instance.db_type not in ("mysql", "postgresql", "mongodb"):
        raise DatabaseError(f"不支持表数据编辑: {instance.db_type}")
    if not changes:
        raise DatabaseError("没有可更新的字段")
    db_name = resolve_effective_db_name(instance, user_id)
    pk_cols = get_table_primary_keys(db, instance, table_name, user_id=user_id)
    if not pk_cols:
        raise DatabaseError("该表没有主键，无法安全更新")

    for k in primary_key:
        if k not in pk_cols:
            raise DatabaseError(f"无效的主键列: {k}")
    for k in changes:
        if k in pk_cols:
            raise DatabaseError("不允许修改主键列")
        _validate_identifier(k, label="列名")

    if instance.db_type == "mongodb":
        from bson import ObjectId

        client, db_name = _get_mongodb_client(instance, db, user_id=user_id)
        db_ = client[db_name] if db_name else client.get_default_database()
        coll = db_[_validate_identifier(table_name, label="表名")]
        oid = primary_key.get("_id")
        if oid is None:
            raise DatabaseError("缺少 _id")
        try:
            filter_doc = {"_id": ObjectId(str(oid))}
        except Exception as exc:
            raise DatabaseError("无效的 _id") from exc
        result = coll.update_one(filter_doc, {"$set": changes})
        return {"affected_rows": result.modified_count, "message": f"已更新 {result.modified_count} 行"}

    import pymysql
    import psycopg2

    change_cols = _validate_columns(list(changes.keys()))
    qtable = _qualified_table(instance, table_name)
    where, where_params = _build_pk_where(instance, primary_key)
    user, password = _resolve_credential(db, instance.credential_id)
    extra = instance.extra_params or None

    if instance.db_type == "mysql":
        set_clause = ", ".join(f"`{c}`=%s" for c in change_cols)
        sql = f"UPDATE {qtable} SET {set_clause} WHERE {where}"
        params = [changes[c] for c in change_cols] + where_params
        tx_entry = _begin_write_tx_if_needed(db, instance, user_id=user_id)
        if tx_entry:
            with tx_entry["conn"].cursor() as cur:
                cur.execute(sql, params)
                affected = cur.rowcount
            return {
                "affected_rows": affected,
                "message": f"已更新 {affected} 行{_TX_PENDING_HINT}",
                "in_transaction": True,
            }
        pool_key = _pool_key_mysql(instance.credential_id, user, instance.host, instance.port, db_name, extra)

        def _update(conn):
            with conn.cursor() as cur:
                cur.execute(sql, params)
                affected = cur.rowcount
            conn.commit()
            return affected

        affected = _run_mysql_with_retry(
            pool_key, instance.host, instance.port, user, password, db_name, extra, _update,
        )
        return {"affected_rows": affected, "message": f"已更新 {affected} 行"}

    set_clause = ", ".join(f'"{c}"=%s' for c in change_cols)
    sql = f"UPDATE {qtable} SET {set_clause} WHERE {where}"
    params = [changes[c] for c in change_cols] + where_params
    tx_entry = _begin_write_tx_if_needed(db, instance, user_id=user_id)
    if tx_entry:
        with tx_entry["conn"].cursor() as cur:
            cur.execute(sql, params)
            affected = cur.rowcount
        return {
            "affected_rows": affected,
            "message": f"已更新 {affected} 行{_TX_PENDING_HINT}",
            "in_transaction": True,
        }
    pool_key = _pool_key_pg(instance.credential_id, user, instance.host, instance.port, db_name)

    def _update(conn):
        with conn.cursor() as cur:
            cur.execute(sql, params)
            affected = cur.rowcount
        conn.commit()
        return affected

    affected = _run_pg_lease(
        pool_key, instance.host, instance.port, user, password, db_name, extra, _update,
    )
    return {"affected_rows": affected, "message": f"已更新 {affected} 行"}


def delete_table_row(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    primary_key: dict[str, Any],
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """按主键删除单行。"""
    if instance.db_type not in ("mysql", "postgresql", "mongodb"):
        raise DatabaseError(f"不支持表数据删除: {instance.db_type}")
    db_name = resolve_effective_db_name(instance, user_id)
    pk_cols = get_table_primary_keys(db, instance, table_name, user_id=user_id)
    if not pk_cols:
        raise DatabaseError("该表没有主键，无法安全删除")
    for k in primary_key:
        if k not in pk_cols:
            raise DatabaseError(f"无效的主键列: {k}")

    if instance.db_type == "mongodb":
        from bson import ObjectId

        client, db_name = _get_mongodb_client(instance, db, user_id=user_id)
        db_ = client[db_name] if db_name else client.get_default_database()
        coll = db_[_validate_identifier(table_name, label="表名")]
        oid = primary_key.get("_id")
        if oid is None:
            raise DatabaseError("缺少 _id")
        try:
            filter_doc = {"_id": ObjectId(str(oid))}
        except Exception as exc:
            raise DatabaseError("无效的 _id") from exc
        result = coll.delete_one(filter_doc)
        return {"affected_rows": result.deleted_count, "message": f"已删除 {result.deleted_count} 行"}

    import pymysql
    import psycopg2

    qtable = _qualified_table(instance, table_name)
    where, where_params = _build_pk_where(instance, primary_key)
    user, password = _resolve_credential(db, instance.credential_id)
    extra = instance.extra_params or None

    if instance.db_type == "mysql":
        sql = f"DELETE FROM {qtable} WHERE {where}"
        tx_entry = _begin_write_tx_if_needed(db, instance, user_id=user_id)
        if tx_entry:
            with tx_entry["conn"].cursor() as cur:
                cur.execute(sql, where_params)
                affected = cur.rowcount
            return {
                "affected_rows": affected,
                "message": f"已删除 {affected} 行{_TX_PENDING_HINT}",
                "in_transaction": True,
            }
        pool_key = _pool_key_mysql(instance.credential_id, user, instance.host, instance.port, db_name, extra)

        def _delete(conn):
            with conn.cursor() as cur:
                cur.execute(sql, where_params)
                affected = cur.rowcount
            conn.commit()
            return affected

        affected = _run_mysql_with_retry(
            pool_key, instance.host, instance.port, user, password, db_name, extra, _delete,
        )
        return {"affected_rows": affected, "message": f"已删除 {affected} 行"}

    sql = f"DELETE FROM {qtable} WHERE {where}"
    tx_entry = _begin_write_tx_if_needed(db, instance, user_id=user_id)
    if tx_entry:
        with tx_entry["conn"].cursor() as cur:
            cur.execute(sql, where_params)
            affected = cur.rowcount
        return {
            "affected_rows": affected,
            "message": f"已删除 {affected} 行{_TX_PENDING_HINT}",
            "in_transaction": True,
        }
    pool_key = _pool_key_pg(instance.credential_id, user, instance.host, instance.port, db_name)

    def _delete(conn):
        with conn.cursor() as cur:
            cur.execute(sql, where_params)
            affected = cur.rowcount
        conn.commit()
        return affected

    affected = _run_pg_lease(
        pool_key, instance.host, instance.port, user, password, db_name, extra, _delete,
    )
    return {"affected_rows": affected, "message": f"已删除 {affected} 行"}


def _normalize_insert_values(values: dict[str, Any]) -> dict[str, Any]:
    """空字符串视为 NULL；保留显式 None。"""
    out: dict[str, Any] = {}
    for k, v in values.items():
        if isinstance(v, str) and v.strip() == "":
            out[k] = None
        else:
            out[k] = v
    return out


def insert_table_row(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    values: dict[str, Any],
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    """插入新行。"""
    if instance.db_type not in ("mysql", "postgresql", "mongodb"):
        raise DatabaseError(f"不支持表数据插入: {instance.db_type}")
    if not values:
        raise DatabaseError("请至少填写一个字段")

    db_name = resolve_effective_db_name(instance, user_id)
    clean = _normalize_insert_values(values)
    cols = _validate_columns(list(clean.keys()))
    qtable = _qualified_table(instance, table_name)
    user, password = _resolve_credential(db, instance.credential_id)
    extra = instance.extra_params or None
    inserted_key: dict[str, Any] = {}

    if instance.db_type == "mongodb":
        from bson import ObjectId

        client, db_name = _get_mongodb_client(instance, db, user_id=user_id)
        db_ = client[db_name] if db_name else client.get_default_database()
        coll = db_[_validate_identifier(table_name, label="表名")]
        doc = dict(clean)
        if "_id" in doc:
            if doc["_id"] is None or str(doc["_id"]).strip() == "":
                doc.pop("_id", None)
            else:
                try:
                    doc["_id"] = ObjectId(str(doc["_id"]))
                except Exception as exc:
                    raise DatabaseError("无效的 _id") from exc
        result = coll.insert_one(doc)
        inserted_key = {"_id": str(result.inserted_id)}
        return {
            "affected_rows": 1,
            "message": "已插入 1 行",
            "inserted_key": inserted_key,
        }

    import pymysql
    import psycopg2

    placeholders = ", ".join(["%s"] * len(cols))
    if instance.db_type == "mysql":
        col_sql = ", ".join(f"`{c}`" for c in cols)
        sql = f"INSERT INTO {qtable} ({col_sql}) VALUES ({placeholders})"
        params = [clean[c] for c in cols]
        tx_entry = _begin_write_tx_if_needed(db, instance, user_id=user_id)
        if tx_entry:
            with tx_entry["conn"].cursor() as cur:
                cur.execute(sql, params)
                last_id = cur.lastrowid
            pk_cols = get_table_primary_keys(db, instance, table_name, user_id=user_id)
            if len(pk_cols) == 1 and last_id:
                inserted_key = {pk_cols[0]: last_id}
            return {
                "affected_rows": 1,
                "message": f"已插入 1 行{_TX_PENDING_HINT}",
                "inserted_key": inserted_key,
                "in_transaction": True,
            }
        pool_key = _pool_key_mysql(instance.credential_id, user, instance.host, instance.port, db_name, extra)

        def _insert(conn):
            with conn.cursor() as cur:
                cur.execute(sql, params)
                last_id = cur.lastrowid
            conn.commit()
            return last_id

        last_id = _run_mysql_with_retry(
            pool_key, instance.host, instance.port, user, password, db_name, extra, _insert,
        )
        pk_cols = get_table_primary_keys(db, instance, table_name, user_id=user_id)
        if len(pk_cols) == 1 and last_id:
            inserted_key = {pk_cols[0]: last_id}
        return {"affected_rows": 1, "message": "已插入 1 行", "inserted_key": inserted_key}

    col_sql = ", ".join(f'"{c}"' for c in cols)
    pk_cols = get_table_primary_keys(db, instance, table_name, user_id=user_id)
    returning = ", ".join(f'"{c}"' for c in pk_cols) if pk_cols else "*"
    sql = f"INSERT INTO {qtable} ({col_sql}) VALUES ({placeholders}) RETURNING {returning}"
    params = [clean[c] for c in cols]
    tx_entry = _begin_write_tx_if_needed(db, instance, user_id=user_id)
    if tx_entry:
        with tx_entry["conn"].cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            if row and pk_cols:
                inserted_key = {pk_cols[i]: _json_safe(row[i]) for i in range(len(pk_cols))}
        return {
            "affected_rows": 1,
            "message": f"已插入 1 行{_TX_PENDING_HINT}",
            "inserted_key": inserted_key,
            "in_transaction": True,
        }
    pool_key = _pool_key_pg(instance.credential_id, user, instance.host, instance.port, db_name)

    def _insert(conn):
        nonlocal inserted_key
        with conn.cursor() as cur:
            cur.execute(sql, params)
            row = cur.fetchone()
            if row and pk_cols:
                inserted_key = {pk_cols[i]: _json_safe(row[i]) for i in range(len(pk_cols))}
        conn.commit()

    try:
        _run_pg_lease(
            pool_key, instance.host, instance.port, user, password, db_name, extra, _insert,
        )
        return {"affected_rows": 1, "message": "已插入 1 行", "inserted_key": inserted_key}
    except Exception as exc:
        raise DatabaseError(str(exc)) from exc


def _validate_column_type(col_type: str) -> str:
    col_type = (col_type or "").strip()
    if not col_type or not _COL_TYPE_RE.match(col_type):
        raise DatabaseError(f"无效的列类型: {col_type!r}")
    return col_type


def get_table_indexes(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    *,
    user_id: int | None = None,
) -> list[dict[str, Any]]:
    """获取表索引列表。"""
    safe_table = _validate_identifier(table_name, label="表名")
    if instance.db_type == "mysql":
        result = execute_query(db, instance, f"SHOW INDEX FROM `{safe_table}`", user_id=user_id)
        grouped: dict[str, dict[str, Any]] = {}
        for row in result.get("rows", []):
            key_name = str(row[2])
            if key_name not in grouped:
                grouped[key_name] = {
                    "name": key_name,
                    "unique": row[1] == 0,
                    "columns": [],
                    "index_type": row[10] if len(row) > 10 else "",
                }
            grouped[key_name]["columns"].append(str(row[4]))
        return list(grouped.values())
    if instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        import psycopg2

        db_name = resolve_effective_db_name(instance, user_id)
        user, password = _resolve_credential(db, instance.credential_id)
        extra = instance.extra_params or None
        pg_kwargs: dict[str, Any] = {
            "host": instance.host,
            "port": instance.port,
            "user": user,
            "password": password,
            "dbname": db_name or "postgres",
            "connect_timeout": _connect_timeout(extra),
        }
        if (extra or {}).get("use_ssl"):
            pg_kwargs["sslmode"] = "require"
        conn = psycopg2.connect(**pg_kwargs)
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT indexname, indexdef
                    FROM pg_indexes
                    WHERE schemaname = %s AND tablename = %s
                    ORDER BY indexname
                    """,
                    (schema, safe_table),
                )
                indexes = []
                for name, indexdef in cur.fetchall():
                    unique = "UNIQUE" in (indexdef or "").upper()
                    cols_match = re.search(r"\(([^)]+)\)", indexdef or "")
                    cols = [c.strip().strip('"') for c in cols_match.group(1).split(",")] if cols_match else []
                    indexes.append({
                        "name": name,
                        "unique": unique,
                        "columns": cols,
                        "index_type": "btree",
                        "definition": indexdef,
                    })
                return indexes
        finally:
            conn.close()
    raise DatabaseError("该数据库类型不支持索引管理")


def _column_def_sql(instance: DatabaseInstance, spec: dict[str, Any], *, mode: str) -> str:
    col_name = _validate_identifier(spec["name"], label="列名")
    col_type = _validate_column_type(spec.get("type", "VARCHAR(255)"))
    nullable = spec.get("nullable", True)
    default = spec.get("default")
    if instance.db_type == "mysql":
        qname = f"`{col_name}`"
        null_sql = "NULL" if nullable else "NOT NULL"
        parts = [qname, col_type, null_sql]
        if default is not None and str(default).strip() != "":
            parts.append(f"DEFAULT {default}")
        if mode == "add" and spec.get("after"):
            after = _validate_identifier(str(spec["after"]), label="列名")
            parts.append(f"AFTER `{after}`")
        return " ".join(parts)
    schema = _pg_schema(instance)
    qname = f'"{col_name}"'
    null_sql = "" if nullable else " NOT NULL"
    default_sql = f" DEFAULT {default}" if default is not None and str(default).strip() != "" else ""
    if mode == "add":
        return f'ADD COLUMN {qname} {col_type}{null_sql}{default_sql}'
    return f'ALTER COLUMN {qname} TYPE {col_type}{null_sql}{default_sql}'


def add_table_column(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    column_spec: dict[str, Any],
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    safe_table = _validate_identifier(table_name, label="表名")
    if instance.db_type == "mysql":
        col_sql = _column_def_sql(instance, column_spec, mode="add")
        sql = f"ALTER TABLE `{safe_table}` ADD COLUMN {col_sql}"
    elif instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        col_sql = _column_def_sql(instance, column_spec, mode="add")
        sql = f'ALTER TABLE "{schema}"."{safe_table}" {col_sql}'
    else:
        raise DatabaseError("该数据库类型不支持列管理")
    execute_query(db, instance, sql, user_id=user_id)
    return {"message": f"已添加列 {column_spec['name']}"}


def modify_table_column(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    column_name: str,
    column_spec: dict[str, Any],
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    safe_table = _validate_identifier(table_name, label="表名")
    _validate_identifier(column_name, label="列名")
    spec = {**column_spec, "name": column_name}
    if instance.db_type == "mysql":
        col_sql = _column_def_sql(instance, spec, mode="modify")
        sql = f"ALTER TABLE `{safe_table}` MODIFY COLUMN {col_sql}"
    elif instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        col_sql = _column_def_sql(instance, spec, mode="modify")
        sql = f'ALTER TABLE "{schema}"."{safe_table}" {col_sql}'
    else:
        raise DatabaseError("该数据库类型不支持列管理")
    execute_query(db, instance, sql, user_id=user_id)
    return {"message": f"已修改列 {column_name}"}


def drop_table_column(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    column_name: str,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    safe_table = _validate_identifier(table_name, label="表名")
    safe_col = _validate_identifier(column_name, label="列名")
    if instance.db_type == "mysql":
        sql = f"ALTER TABLE `{safe_table}` DROP COLUMN `{safe_col}`"
    elif instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        sql = f'ALTER TABLE "{schema}"."{safe_table}" DROP COLUMN "{safe_col}"'
    else:
        raise DatabaseError("该数据库类型不支持列管理")
    execute_query(db, instance, sql, user_id=user_id)
    return {"message": f"已删除列 {column_name}"}


def add_table_index(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    index_spec: dict[str, Any],
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    safe_table = _validate_identifier(table_name, label="表名")
    idx_name = _validate_identifier(index_spec["name"], label="索引名")
    columns = index_spec.get("columns") or []
    if not columns:
        raise DatabaseError("请指定索引列")
    safe_cols = [_validate_identifier(str(c), label="列名") for c in columns]
    unique = bool(index_spec.get("unique"))
    if instance.db_type == "mysql":
        col_list = ", ".join(f"`{c}`" for c in safe_cols)
        uniq = "UNIQUE " if unique else ""
        sql = f"CREATE {uniq}INDEX `{idx_name}` ON `{safe_table}` ({col_list})"
    elif instance.db_type == "postgresql":
        schema = _pg_schema(instance)
        col_list = ", ".join(f'"{c}"' for c in safe_cols)
        uniq = "UNIQUE " if unique else ""
        sql = f'CREATE {uniq}INDEX "{idx_name}" ON "{schema}"."{safe_table}" ({col_list})'
    else:
        raise DatabaseError("该数据库类型不支持索引管理")
    execute_query(db, instance, sql, user_id=user_id)
    return {"message": f"已创建索引 {idx_name}"}


def drop_table_index(
    db: Session,
    instance: DatabaseInstance,
    table_name: str,
    index_name: str,
    *,
    user_id: int | None = None,
) -> dict[str, Any]:
    safe_table = _validate_identifier(table_name, label="表名")
    safe_idx = _validate_identifier(index_name, label="索引名")
    if safe_idx.upper() == "PRIMARY":
        raise DatabaseError("不能删除主键索引，请通过表设计器修改主键")
    if instance.db_type == "mysql":
        sql = f"ALTER TABLE `{safe_table}` DROP INDEX `{safe_idx}`"
    elif instance.db_type == "postgresql":
        sql = f'DROP INDEX IF EXISTS "{safe_idx}"'
    else:
        raise DatabaseError("该数据库类型不支持索引管理")
    execute_query(db, instance, sql, user_id=user_id)
    return {"message": f"已删除索引 {index_name}"}
