"""Shared pytest fixtures for the legacy agent/engine subsystem.

Most test modules manage their own isolated in-memory SQLite engine and
never touch ``agent_service.database``. The handful of tests that exercise
``core_engine.engine`` / ``agent_service.crud`` directly go through the
real (async) engine configured in ``agent_service.database``, so its
tables need to exist there once per test session.

``agent_service/database.py`` reads DATABASE_URL at import time, defaulting
to ``sqlite+aiosqlite:///./llmfed.db`` — the same file a local dev server
would use — when it isn't set. Point it at a throwaway file before that
module (or anything importing it) is first loaded, so running the suite
locally can never create tables in or commit rows to real application
data. This only takes effect if DATABASE_URL isn't already set (CI sets
its own), and the file is removed again at the end of the session.
"""

import atexit
import os
import pathlib
import tempfile
import weakref

_TEST_DB_PATH = pathlib.Path(__file__).parent / ".test_agent_service.db"
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{_TEST_DB_PATH}")

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from agent_service.database import engine as agent_db_engine
from models.db_models import Base as AgentBase


def sa_event_target(obj):
    """Return the underlying synchronous SQLAlchemy object for event listeners."""
    if hasattr(obj, "sync_session"):
        return obj.sync_session
    if hasattr(obj, "_proxied"):
        return obj._proxied
    return obj


def make_test_async_engine():
    """Create a temp-file SQLite async engine with NullPool safe across event loops."""
    shm_dir = "/dev/shm" if os.path.isdir("/dev/shm") and os.access("/dev/shm", os.W_OK) else None
    fd, path = tempfile.mkstemp(prefix="llmfed_test_", suffix=".db", dir=shm_dir)
    os.close(fd)
    atexit.register(lambda p=path: pathlib.Path(p).unlink(missing_ok=True))
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{path}",
        connect_args={"timeout": 30},
        poolclass=NullPool,
    )

    @event.listens_for(sa_event_target(engine), "connect")
    def _set_fast_sqlite_pragmas(dbapi_conn, _connection_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA synchronous=OFF")
        cursor.execute("PRAGMA journal_mode=MEMORY")
        cursor.close()

    weakref.finalize(engine, pathlib.Path(path).unlink, missing_ok=True)
    return engine


@pytest_asyncio.fixture(scope="session", loop_scope="session", autouse=True)
async def _create_agent_service_tables():
    async with agent_db_engine.begin() as conn:
        await conn.run_sync(AgentBase.metadata.create_all)
    yield
    await agent_db_engine.dispose()
    _TEST_DB_PATH.unlink(missing_ok=True)


@pytest.fixture
def fake_llm(monkeypatch):
    """Route every ``get_llm()`` caller to an offline FakeProvider.

    Yields the provider so a test can queue replies (``fake_llm.queue(...)``)
    and inspect ``fake_llm.calls``. This does not turn the LLM on: callers
    still check their own enable switch, which a test sets as it needs.
    """
    from llm_abstraction import provider as llm_provider

    llm = llm_provider.LLMAbstraction(provider="fake")
    monkeypatch.setattr(llm_provider, "_default_llm", llm)
    try:
        from game_service import character_agent
    except ImportError:  # pragma: no cover - game_service always importable here
        character_agent = None
    if character_agent is not None:
        monkeypatch.setattr(character_agent, "_llm_instance", None)
    yield llm.provider
