"""Skrivebeskyttet databasesesjon for lokal diagnostikk."""

from __future__ import annotations

import sqlite3

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from ..config import settings


def readonly_session():
    db_path = settings.sqlite_db_path
    if db_path is None:
        from .session import SessionLocal

        return SessionLocal(), None
    uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
    engine = create_engine(
        "sqlite:///",
        creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False),
    )

    @event.listens_for(engine, "connect")
    def _readonly(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA query_only=ON")
        cursor.close()

    session = sessionmaker(bind=engine)()
    return session, engine
