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

import os
import pathlib

_TEST_DB_PATH = pathlib.Path(__file__).parent / ".test_agent_service.db"
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{_TEST_DB_PATH}")

import pytest
import pytest_asyncio

from agent_service.database import engine as agent_db_engine
from models.db_models import Base as AgentBase


@pytest_asyncio.fixture(scope="session", autouse=True)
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


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Clear in-memory rate-limit counters so tests do not leak quota across cases."""
    from api_gateway import tries
    from api_gateway.limiter import limiter

    limiter._storage.reset()
    tries.passwords.clear()
    tries.signup_codes.clear()
    yield
    limiter._storage.reset()
    tries.passwords.clear()
    tries.signup_codes.clear()


@pytest.fixture(autouse=True)
def _nothing_goes_wrong_at_the_building(monkeypatch):
    """Trouble on a live night (tests/test_trouble.py) would stop other live-night tests at random."""
    from game_service import trouble_service
    monkeypatch.setattr(trouble_service, "ODDS", 0.0)


@pytest.fixture
def small():
    """A tiny world to fill by hand: see tests/small_world.py."""
    from tests.small_world import small_world

    with small_world() as world:
        yield world


@pytest.fixture
def small_api(small, monkeypatch):
    """``small`` behind the real routes (see ``tests.small_world.Api``)."""
    from fastapi.testclient import TestClient

    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from tests.small_world import Api

    token = TokenData(user_id="nobody")

    def database():
        try:
            yield small.db
        finally:
            small.db.rollback()  # what a request didn't commit is gone, as with its own session

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, database)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: token)
    small.db.commit()
    return Api(small, TestClient(app, base_url="http://localhost"), token)


@pytest.fixture(autouse=True)
def _a_fresh_llm_day():
    """What the server spent on the LLM today is kept for the process, so don't carry it between tests."""
    from game_service import llm_policy

    llm_policy.reset_server_day()
    yield
