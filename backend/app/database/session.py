"""SQLAlchemy engine and session factory.

SQLite-specific PRAGMA / pool settings are isolated here so business logic
never needs to know the dialect.
"""

from __future__ import annotations

import logging

from time import perf_counter

from sqlalchemy import create_engine, event, pool
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from ..config import settings

logger = logging.getLogger(__name__)

SQLALCHEMY_DATABASE_URL = settings.DATABASE_URL


def configure_sqlite(dbapi_conn, connection_record) -> None:
    """Apply desktop-friendly SQLite PRAGMAs on each new connection."""
    cursor = dbapi_conn.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.execute("PRAGMA cache_size=-64000")
        cursor.execute("PRAGMA temp_store=MEMORY")
        cursor.execute("PRAGMA optimize")
    finally:
        cursor.close()
    logger.debug("SQLite PRAGMA settings applied")


def create_db_engine(database_url: str | None = None) -> Engine:
    """Create an engine for the given URL (defaults to settings.DATABASE_URL)."""
    url = database_url or settings.DATABASE_URL
    if url.startswith("sqlite"):
        # NullPool: one connection per checkout. StaticPool shares a single connection
        # across FastAPI's sync threadpool and causes sqlite3.InterfaceError under
        # concurrent /api/analysis requests.
        eng = create_engine(
            url,
            connect_args={
                "check_same_thread": False,
                "timeout": 30,
            },
            poolclass=pool.NullPool,
            echo=False,
        )
        event.listen(eng, "connect", configure_sqlite)
        _listen_query_timing(eng)
        return eng

    timed = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=20,
    )
    _listen_query_timing(timed)
    return timed


def _listen_query_timing(eng: Engine) -> None:
    @event.listens_for(eng, "before_cursor_execute")
    def _before(conn, cursor, statement, parameters, context, executemany):
        conn.info["query_started"] = perf_counter()

    @event.listens_for(eng, "after_cursor_execute")
    def _after(conn, cursor, statement, parameters, context, executemany):
        started = conn.info.pop("query_started", None)
        if started is None:
            return
        from ..services.request_observability import add_db_query

        add_db_query((perf_counter() - started) * 1000)


engine = create_db_engine(SQLALCHEMY_DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
