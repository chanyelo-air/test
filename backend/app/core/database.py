from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.config.platform_capacity import get_sqlalchemy_pool_kwargs

_connect_args: dict = {}
_engine_kwargs: dict = {"pool_pre_ping": True}

if settings.database_url.startswith("sqlite"):
    # 多线程（Uvicorn + Celery + 流水线 WS）共用 SQLite 时避免连接池占锁导致登录/API 卡死
    _connect_args["check_same_thread"] = False
    _connect_args["timeout"] = 30
    _engine_kwargs["poolclass"] = NullPool
else:
    _engine_kwargs.update(get_sqlalchemy_pool_kwargs())

engine = create_engine(settings.database_url, connect_args=_connect_args, **_engine_kwargs)


def _sqlite_wal(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA cache_size=-64000")
    cursor.execute("PRAGMA temp_store=MEMORY")
    cursor.close()


if settings.database_url.startswith("sqlite"):
    event.listen(engine, "connect", _sqlite_wal)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
