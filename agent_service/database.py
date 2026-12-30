import os
import logging
import sqlite3
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base, sessionmaker

from agent_service import json_text

logger = logging.getLogger(__name__)


def _configure_sqlite_connection(dbapi_connection, _connection_record) -> None:
    """Enable WAL mode and a 30s busy timeout on SQLite connections."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=30000")
    finally:
        cursor.close()


# Use aiosqlite for async sqlite
DEFAULT_URL = "sqlite+aiosqlite:///./llmfed.db"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_URL)

# Fallback conversion for sqlite URLs missing +aiosqlite
if DATABASE_URL.startswith("sqlite:///") and not DATABASE_URL.startswith("sqlite+aiosqlite:///"):
    DATABASE_URL = DATABASE_URL.replace("sqlite:///", "sqlite+aiosqlite:///")
# Fallback conversion for postgres URLs missing +asyncpg
if DATABASE_URL.startswith("postgresql://") and not DATABASE_URL.startswith("postgresql+asyncpg://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")

# How long a request waits for another one to finish writing to a SQLite file. Seven days of a
# five-player world in its third year take about ten seconds in one transaction, and longer on a
# small server.
SQLITE_WAIT_SECONDS = 60
SQLITE_CONNECT_ARGS = {"timeout": SQLITE_WAIT_SECONDS, "isolation_level": "IMMEDIATE"}


def queue_sqlite_writers(sqlite_engine: Engine) -> None:
    """Make a SQLite write transaction wait its turn at the start, where waiting works.

    SQLite lets one writer in at a time. A transaction that reads first and then writes is refused at
    once ("database is locked") when someone else is writing, however long the timeout, because both
    could wait forever. ``isolation_level`` "IMMEDIATE" covers ordinary writes; a savepoint starts its
    own transaction, so it needs the same here.
    """
    @event.listens_for(sqlite_engine, "savepoint")
    def _begin_before_savepoint(conn: Connection, _name) -> None:
        raw = conn.connection.dbapi_connection
        if not raw.in_transaction:
            raw.execute("BEGIN IMMEDIATE")


def read_while_writing(sqlite_engine: Engine) -> None:
    """Let pages read a SQLite file while a week is being written to it.

    By default nobody can read while a big transaction is saved, so every page stops until the week is
    done. With a write-ahead log, readers see the world as it was before the week and carry on. New
    pages of the database go to ``<file>-wal`` first, so copy a running game with
    ``scripts/backup_sqlite.py``, not by copying the file.
    """
    @event.listens_for(sqlite_engine, "connect")
    def _use_write_ahead_log(raw, _record) -> None:
        cursor = raw.cursor()
        try:
            cursor.execute("PRAGMA journal_mode = WAL")
            mode = cursor.fetchone()
            if mode and mode[0] == "wal":
                # Safe with this log: a power cut can lose the last moments, never the file.
                cursor.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.OperationalError as exc:
            # A read-only file, or another program is using it just now. It still works, the slower way.
            logger.warning("SQLite keeps its old journal: %s", exc)
        finally:
            cursor.close()


engine = create_async_engine(
    DATABASE_URL,
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
    connect_args=dict(SQLITE_CONNECT_ARGS) if "sqlite" in DATABASE_URL else {},
    json_deserializer=json_text.read,
)
if DATABASE_URL.startswith("sqlite"):
    event.listen(engine.sync_engine, "connect", _configure_sqlite_connection)

if DATABASE_URL.startswith("sqlite"):
    read_while_writing(engine.sync_engine)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False
)

Base = declarative_base()

# Sync engine for call sites that still use the classic Session API
# (db.query / db.commit without await). Async get_db() stays for routes
# that already await AsyncSession. FastAPI runs this sync dependency in a
# worker thread while async endpoints use the session on the event loop, so
# sqlite must not enforce same-thread checks.
SYNC_DATABASE_URL = (
    DATABASE_URL
    .replace("sqlite+aiosqlite:///", "sqlite:///", 1)
    .replace("postgresql+asyncpg://", "postgresql+psycopg2://", 1)
)
_sync_connect_args = {"check_same_thread": False, **SQLITE_CONNECT_ARGS} if SYNC_DATABASE_URL.startswith("sqlite") else {}
sync_engine = create_engine(
    SYNC_DATABASE_URL,
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
    connect_args=_sync_connect_args,
    json_deserializer=json_text.read,
)
if SYNC_DATABASE_URL.startswith("sqlite"):
    event.listen(sync_engine, "connect", _configure_sqlite_connection)
    queue_sqlite_writers(sync_engine)
    read_while_writing(sync_engine)
SessionLocal = sessionmaker(bind=sync_engine, autoflush=False)


async def get_db():
    """Async dependency to yield a database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


def get_db_sync():
    """Sync dependency for routes that still use Session.query/commit.

    Wrestling-game routes pass this session into sync game_service helpers.
    Do not use it for routes that await AsyncSession.execute/commit.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _model_base():
    # Models register on models.db_models.Base, not the unused Base above.
    import models  # noqa: F401
    from models.db_models import Base as ModelBase
    return ModelBase


def _initialize_tables(conn: Connection) -> None:
    _model_base().metadata.create_all(conn)
    if conn.dialect.name == "sqlite":
        inspector = inspect(conn)
        if not inspector.has_table("alembic_version"):
            show_columns = {column["name"] for column in inspector.get_columns("shows")}
            if "is_canceled" not in show_columns:
                conn.exec_driver_sql("ALTER TABLE shows ADD COLUMN is_canceled BOOLEAN DEFAULT 0 NOT NULL")
            if "audience_impact" not in show_columns:
                conn.exec_driver_sql("ALTER TABLE shows ADD COLUMN audience_impact JSON")
            if "quarter_hours" not in show_columns:
                conn.exec_driver_sql("ALTER TABLE shows ADD COLUMN quarter_hours JSON")
            if not any(column["name"] == "injury" for column in inspector.get_columns("game_wrestlers")):
                conn.exec_driver_sql("ALTER TABLE game_wrestlers ADD COLUMN injury JSON")
            if not any(column["name"] == "notes" for column in inspector.get_columns("matches")):
                conn.exec_driver_sql("ALTER TABLE matches ADD COLUMN notes JSON")
            if not any(column["name"] == "fan_base_snapshot" for column in inspector.get_columns("game_federations")):
                conn.exec_driver_sql("ALTER TABLE game_federations ADD COLUMN fan_base_snapshot JSON")
            segment_columns = {column["name"] for column in inspector.get_columns("show_segments")}
            for name in ("slot", "angle"):
                if name not in segment_columns:
                    conn.exec_driver_sql(f"ALTER TABLE show_segments ADD COLUMN {name} JSON")
            offer_columns = {column["name"] for column in inspector.get_columns("talent_offers")}
            for name, sql_type in (("source_contract_id", "VARCHAR"), ("buyout_fee", "FLOAT"), ("outcome", "TEXT")):
                if name not in offer_columns:
                    conn.exec_driver_sql(f"ALTER TABLE talent_offers ADD COLUMN {name} {sql_type}")
            for table, column in (("show_segments", "match_id"), ("matches", "championship_id"),
                                  ("matches", "referee_id")):
                conn.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS ix_{table}_{column} ON {table} ({column})")


async def init_db():
    """Initialize the database tables asynchronously."""
    async with engine.begin() as conn:
        await conn.run_sync(_initialize_tables)
        logger.info("Database initialized successfully.")


def init_db_sync():
    """Initialize the database tables synchronously (CLI/script use)."""
    with sync_engine.begin() as conn:
        _initialize_tables(conn)
    logger.info("Database initialized successfully (sync).")
