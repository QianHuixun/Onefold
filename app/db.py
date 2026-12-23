"""数据库连接与会话。单机 SQLite，WAL 模式。"""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import event
from sqlmodel import Session, SQLModel, create_engine

from .config import DB_PATH

engine = create_engine(
    f"sqlite:///{DB_PATH}",
    connect_args={"check_same_thread": False},
    echo=False,
)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(dbapi_connection, _record):  # noqa: ANN001
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA foreign_keys=ON")
    # 每日任务和 Web 请求会同时写，等锁最多 5 秒再报错
    cur.execute("PRAGMA busy_timeout=5000")
    cur.close()


def init_db() -> None:
    from . import models  # noqa: F401  确保表已注册

    SQLModel.metadata.create_all(engine)
    _add_missing_columns()

    # 全文索引与三支同步触发器
    from .search import ensure_fts

    with Session(engine) as session:
        ensure_fts(session)

    # 旧库的 event_update 是后建的，补一个唯一索引
    with engine.connect() as conn:
        conn.exec_driver_sql(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_event_update_seq "
            "ON event_update(event_id, seq)"
        )
        conn.commit()


# 已有库升级用。create_all 只建表，不会给旧表加列。
_EVENT_COLUMNS: dict[str, str] = {
    "summary_source": "VARCHAR NOT NULL DEFAULT ''",
    "story": "TEXT NOT NULL DEFAULT ''",
    "story_source": "VARCHAR NOT NULL DEFAULT ''",
    "story_points": "TEXT NOT NULL DEFAULT ''",
    "story_disagreements": "TEXT NOT NULL DEFAULT ''",
    "story_meta": "TEXT NOT NULL DEFAULT '{}'",
    "story_at": "DATETIME",
    "tracking_state": "VARCHAR NOT NULL DEFAULT 'closed'",
    "update_count": "INTEGER NOT NULL DEFAULT 0",
    "last_update_at": "DATETIME",
    "story_stale": "INTEGER NOT NULL DEFAULT 0",
}

_ARTICLE_COLUMNS: dict[str, str] = {
    "angle": "VARCHAR NOT NULL DEFAULT ''",
    "title_zh": "TEXT NOT NULL DEFAULT ''",
    "lead_zh": "TEXT NOT NULL DEFAULT ''",
}


def _sync_table_columns(conn, table: str, columns: dict[str, str]) -> None:  # noqa: ANN001
    existing = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info('{table}')")}
    if not existing:
        return
    for column, ddl in columns.items():
        if column not in existing:
            conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _add_missing_columns() -> None:
    """create_all 不会给已有表加列，这里做一次轻量迁移。"""
    with engine.connect() as conn:
        _sync_table_columns(conn, "event", _EVENT_COLUMNS)
        _sync_table_columns(conn, "article", _ARTICLE_COLUMNS)
        conn.commit()


def get_session() -> Generator[Session, None, None]:
    with Session(engine) as session:
        yield session
