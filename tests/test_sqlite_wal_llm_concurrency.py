"""Regression tests proving SQLite WAL + lock release prevent cross-world stalls during LLM calls."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import _configure_sqlite_connection, get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import character_agent, llm_policy
from game_service import rival_service as rivals
from game_service.world_ticker import WorldTicker
from models.db_models import Base
from models.game_models import (
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    PlayerDB,
    UserDB,
    WorldDB,
)

TODAY = "2026-04-01"


def _seed_two_worlds(db):
    for suffix in ("a", "b"):
        wid = f"world-{suffix}"
        fid = f"fed-{suffix}"
        rival_fid = f"rival-{suffix}"
        uid = f"user-{suffix}"
        wrestler_id = f"wrestler-{suffix}"
        db.add(WorldDB(
            id=wid,
            name=f"World {suffix.upper()}",
            current_game_date=TODAY,
            world_config={"seed": 11 if suffix == "a" else 22, "llm": {"mode": "full"}},
        ))
        db.add(GameFederationDB(
            id=fid, world_id=wid, name=f"Fed {suffix.upper()}",
            short_name=f"F{suffix.upper()}", is_npc=False, budget=500_000,
        ))
        db.add(GameFederationDB(
            id=rival_fid, world_id=wid, name=f"Rival {suffix.upper()}",
            short_name=f"R{suffix.upper()}", is_npc=True, budget=500_000,
        ))
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        db.flush()
        db.add(PlayerDB(user_id=uid, world_id=wid, player_type="promoter", federation_id=fid))
        db.add(GameWrestlerDB(
            id=wrestler_id, world_id=wid, name=f"Star {suffix.upper()}",
            morale=60, popularity=80, is_active=True, is_injured=False,
        ))
        db.flush()
        db.add(ContractDB(
            id=f"c-{suffix}", world_id=wid, federation_id=fid, wrestler_id=wrestler_id,
            salary_weekly=3000, start_date="2025-01-01", end_date="2026-12-31", status="active",
        ))
        db.flush()
        rivals.ensure_rivals(db, db.get(WorldDB, wid))


@pytest_asyncio.fixture
async def two_world_api(tmp_path, monkeypatch):
    db_file = tmp_path / "cross_world.db"
    sync_eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    event.listen(sync_eng, "connect", _configure_sqlite_connection)
    async_eng = create_async_engine(f"sqlite+aiosqlite:///{db_file}")
    event.listen(async_eng.sync_engine, "connect", _configure_sqlite_connection)
    Base.metadata.create_all(sync_eng)
    sessions = sessionmaker(bind=sync_eng, autoflush=False)
    with sessions.begin() as db:
        _seed_two_worlds(db)

    tokens = {
        s: {"Authorization": f"Bearer {create_access_token({'sub': f'user-{s}'})}"}
        for s in ("a", "b")
    }

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=async_eng)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await async_eng.dispose()
        sync_eng.dispose()


def test_api_talk_releases_db_lock_during_llm_call(two_world_api, monkeypatch):
    client, tokens, _sessions = two_world_api
    monkeypatch.setenv("LLMFED_USE_LLM", "1")

    llm_entered = Event()

    def slow_llm(system_msg, user_msg, fallback="", **_kwargs):
        if "Fed A" in user_msg:
            llm_entered.set()
            time.sleep(1.0)
            return "Slow AI reply for World A."
        return "Fast AI reply for World B."

    monkeypatch.setattr(character_agent, "_llm_call", slow_llm)

    def talk_a():
        return client.post(
            "/game/federations/fed-a/talks",
            headers=tokens["a"],
            json={"wrestler_id": "wrestler-a", "approach": "praise"},
        )

    def talk_b():
        t0 = time.monotonic()
        resp = client.post(
            "/game/federations/fed-b/talks",
            headers=tokens["b"],
            json={"wrestler_id": "wrestler-b", "approach": "praise"},
        )
        return resp, time.monotonic() - t0

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(talk_a)
        assert llm_entered.wait(timeout=5.0), "World A did not enter _llm_call"
        resp_b, elapsed_b = talk_b()
        resp_a = fut_a.result(timeout=5.0)

    assert resp_a.status_code == 200, resp_a.text
    assert resp_b.status_code == 200, resp_b.text
    assert resp_a.json()["voiced_by_ai"] is True
    assert resp_b.json()["voiced_by_ai"] is True
    assert elapsed_b < 0.2, f"World B stalled for {elapsed_b:.3f}s while World A ran LLM"


def test_api_rival_talk_releases_db_lock_during_llm_call(two_world_api, monkeypatch):
    client, tokens, _sessions = two_world_api
    monkeypatch.setenv("LLMFED_USE_LLM", "1")

    llm_entered = Event()

    def slow_llm(system_msg, user_msg, fallback="", **_kwargs):
        if "Fed A" in user_msg:
            llm_entered.set()
            time.sleep(1.0)
            return "Slow rival reply for World A."
        return "Fast rival reply for World B."

    monkeypatch.setattr(character_agent, "_llm_call", slow_llm)

    def talk_a():
        return client.post(
            "/game/worlds/world-a/rivals/rival-a/talks",
            headers=tokens["a"],
            json={"approach": "respect", "words": "Good work."},
        )

    def talk_b():
        t0 = time.monotonic()
        resp = client.post(
            "/game/worlds/world-b/rivals/rival-b/talks",
            headers=tokens["b"],
            json={"approach": "respect", "words": "Good work."},
        )
        return resp, time.monotonic() - t0

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(talk_a)
        assert llm_entered.wait(timeout=5.0), "World A rival talk did not enter _llm_call"
        resp_b, elapsed_b = talk_b()
        resp_a = fut_a.result(timeout=5.0)

    assert resp_a.status_code == 200, resp_a.text
    assert resp_b.status_code == 200, resp_b.text
    assert elapsed_b < 0.2, f"World B rival talk stalled for {elapsed_b:.3f}s while World A ran LLM"


def test_world_ticker_releases_db_lock_during_character_agency_llm(tmp_path, monkeypatch):
    db_file = tmp_path / "ticker_concurrency.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _configure_sqlite_connection)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)

    with Session.begin() as db:
        _seed_two_worlds(db)

    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.setattr(llm_policy, "allowed", lambda _feature: True)

    # Guarantee character agency triggers on the first tick for World A without affecting earlier tick phases.
    real_agency = character_agent.tick_character_agency

    def deterministic_agency(*args, **kwargs):
        real_rand = character_agent.random.random
        character_agent.random.random = lambda: 0.01
        try:
            return real_agency(*args, **kwargs)
        finally:
            character_agent.random.random = real_rand

    llm_entered = Event()

    def slow_llm(system_msg, user_msg, fallback="", feature="character_agency", **_kwargs):
        if feature == "character_agency":
            llm_entered.set()
            time.sleep(1.0)
            return "ACTION: cut_promo\nREASONING: Making a statement."
        return fallback

    monkeypatch.setattr(character_agent, "_llm_call", slow_llm)
    monkeypatch.setattr(character_agent, "tick_character_agency", deterministic_agency)

    def tick_world_a():
        s = Session()
        try:
            return WorldTicker(s, "world-a").tick(1)
        finally:
            s.close()

    def write_world_b():
        t0 = time.monotonic()
        s = Session()
        try:
            w = s.get(WorldDB, "world-b")
            w.description = "Updated concurrently during World A LLM"
            s.commit()
        finally:
            s.close()
        return time.monotonic() - t0

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            fut_a = pool.submit(tick_world_a)
            assert llm_entered.wait(timeout=5.0), "WorldTicker did not enter character_agency _llm_call"
            elapsed_b = write_world_b()
            result_a = fut_a.result(timeout=5.0)
    finally:
        engine.dispose()

    assert result_a["days_advanced"] == 1
    assert elapsed_b < 0.2, f"World B write stalled for {elapsed_b:.3f}s during World A tick LLM"
