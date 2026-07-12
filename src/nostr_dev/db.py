"""Database setup and helpers."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from sqlite3 import Connection as SQLiteConnection

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

import nostr_dev.models  # noqa: F401
from nostr_dev.config import AppConfig, load_config


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.expanduser().resolve().as_posix()}"


def create_db_engine(config: AppConfig | None = None) -> Engine:
    """Create a SQLModel engine for the configured SQLite database."""
    app_config = config or load_config()
    app_config.db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        _sqlite_url(app_config.db_path),
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragmas(dbapi_connection: object, _connection_record: object) -> None:
        if isinstance(dbapi_connection, SQLiteConnection):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


@contextmanager
def get_session(config: AppConfig | None = None) -> Iterator[Session]:
    """Yield a SQLModel session for the configured database."""
    engine = create_db_engine(config)
    with Session(engine) as session:
        yield session


def create_all(config: AppConfig | None = None) -> None:
    """Create all SQLModel tables for the configured database."""
    engine = create_db_engine(config)
    SQLModel.metadata.create_all(engine)
