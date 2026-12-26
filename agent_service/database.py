import os
import logging
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base, sessionmaker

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
# five-player world in its third year take about ten seconds in one transaction.
SQLITE_WAIT_SECONDS = 30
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


engine = create_async_engine(
    DATABASE_URL,
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
    connect_args=dict(SQLITE_CONNECT_ARGS) if "sqlite" in DATABASE_URL else {},
)
if DATABASE_URL.startswith("sqlite"):
    event.listen(engine.sync_engine, "connect", _configure_sqlite_connection)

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
)
if SYNC_DATABASE_URL.startswith("sqlite"):
    event.listen(sync_engine, "connect", _configure_sqlite_connection)
    queue_sqlite_writers(sync_engine)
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
