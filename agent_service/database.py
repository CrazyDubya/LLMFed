import os
import logging
from sqlalchemy import inspect
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base

logger = logging.getLogger(__name__)

# Use aiosqlite for async sqlite
DEFAULT_URL = "sqlite+aiosqlite:///./llmfed.db"
DATABASE_URL = os.getenv("DATABASE_URL", DEFAULT_URL)

# Fallback conversion for sqlite URLs missing +aiosqlite
if DATABASE_URL.startswith("sqlite:///") and not DATABASE_URL.startswith("sqlite+aiosqlite:///"):
    DATABASE_URL = DATABASE_URL.replace("sqlite:///", "sqlite+aiosqlite:///")
# Fallback conversion for postgres URLs missing +asyncpg
if DATABASE_URL.startswith("postgresql://") and not DATABASE_URL.startswith("postgresql+asyncpg://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")

engine = create_async_engine(
    DATABASE_URL,
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False
)

Base = declarative_base()


async def get_db():
    """Async dependency to yield a database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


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
