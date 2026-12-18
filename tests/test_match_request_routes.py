from sqlalchemy.pool import NullPool
"""Persist match requests across HTTP action submission and world ticks."""

import json
import zlib
from datetime import datetime, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import show_service
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchParticipantDB, PlayerActionDB, PlayerDB, ShowDB, UserDB, WorldDB,
    WrestlerIntentDB,
)


async def _requests(db, wrestler_id="wrestler"):
    return list((await db.scalars(select(WrestlerIntentDB).filter_by(wrestler_id=wrestler_id).order_by(WrestlerIntentDB.created_date, WrestlerIntentDB.created_at))).all())


@pytest_asyncio.fixture
async def match_client(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'requests.db'}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'requests.db'}", poolclass=NullPool)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        db.add_all([
            WorldDB(id="world", name="Request World", current_game_date="2026-01-04"),
            UserDB(id="user", username="requester", email="requester@example.test", password_hash="unused"),
        ])
        await db.flush()
        db.add_all([
            GameFederationDB(id="fed", world_id="world", name="Request Federation", is_npc=False),
            GameWrestlerDB(id="wrestler", world_id="world", name="Challenger", popularity=30),
            GameWrestlerDB(id="opponent", world_id="world", name="Opponent", popularity=30),
        ])
        await db.flush()
        db.add(PlayerDB(user_id="user", world_id="world", player_type="wrestler", wrestler_id="wrestler"))
        db.add_all(ContractDB(world_id="world", federation_id="fed", wrestler_id=wid,
                              start_date="2026-01-01") for wid in ["wrestler", "opponent"])

    async def override_db():
        async with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)

    async def override_auth_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_auth_db)
    token = create_access_token({"sub": "user"})
    with TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"},
                    raise_server_exceptions=False) as client:
        yield client, sessions
    await engine.dispose()
    await auth_engine.dispose()


@pytest.mark.parametrize("action_type", ["request_match", "open_challenge"])
@pytest.mark.parametrize("config", [{}, {"difficulty": "normal"}, {
    "difficulty": "normal", "pending_match_requests": [
        {"wrestler_id": "someone-else", "date": "2026-01-01", "type": "request_match"},
        {"wrestler_id": "wrestler", "date": "2025-12-01", "type": "request_match"},
    ],
}], ids=["empty", "nonempty", "existing-requests"])
async def test_match_request_persists(match_client, action_type, config):
    client, sessions = match_client
    async with sessions.begin() as db:
        (await db.get(WorldDB, "world")).world_config = config
    path = "/game/worlds/world"
    payload = {"action_type": action_type, "action_data": {"wrestler_id": "wrestler"}}
    submitted = client.post(f"{path}/actions", json=payload)
    print(f"POST {path}/actions {json.dumps(payload)} -> {submitted.status_code} {submitted.text}")
    assert submitted.status_code == 202, submitted.text
    tick = client.post(f"{path}/tick")
    assert tick.status_code == 200, tick.text
    actions = client.get(f"{path}/actions")
    print(f"GET {path}/actions -> {actions.status_code} {actions.text}")
    assert actions.json()[0]["status"] == "completed", actions.text
    async with sessions() as db:
        persisted = (await db.get(WorldDB, "world")).world_config
        requests = await _requests(db)
        print(f"Fresh database session world_config: {json.dumps(persisted, sort_keys=True)}")
        # The request is now a wrestler intent; the old world_config queue is retired.
        assert len(requests) == 1
        request = requests[0]
        assert (request.federation_id, request.source, request.created_date) == ("fed", "player", "2026-01-05")
        # A player-run federation's promoter answers it.
        assert request.status == "pending"
        if action_type == "open_challenge":
            assert (request.intent_type, request.target_wrestler_id) == ("challenge", "opponent")
        else:
            assert (request.intent_type, request.target_wrestler_id) == ("match_request", None)
    expected_config = {k: v for k, v in config.items() if k != "pending_match_requests"}
    if action_type == "request_match":
        expected_config["last_match_request_dates"] = {"wrestler": "2026-01-05"}
    assert persisted == expected_config


@pytest.mark.parametrize("action_type", ["request_match", "open_challenge"])
async def test_match_request_rejects_missing_wrestler(match_client, action_type):
    client, sessions = match_client
    config = {"difficulty": "normal"}
    async with sessions.begin() as db:
        (await db.get(WorldDB, "world")).world_config = config
    response = client.post("/game/worlds/world/actions", json={
        "action_type": action_type,
        "action_data": {"wrestler_id": "missing"},
    })
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Wrestler not found in this world"
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(PlayerActionDB).filter_by(world_id="world")) or 0) == 0
        assert (await db.get(WorldDB, "world")).world_config == config


@pytest.mark.parametrize("action_type", ["request_match", "open_challenge"])
@pytest.mark.parametrize("case", ["no-contract", "unavailable"])
async def test_match_request_without_booking_preserves_config(match_client, action_type, case):
    client, sessions = match_client
    config = {"difficulty": "normal"}
    async with sessions.begin() as db:
        (await db.get(WorldDB, "world")).world_config = config
        if case == "unavailable" and action_type == "request_match":
            db.add(WrestlerIntentDB(world_id="world", federation_id="fed", wrestler_id="wrestler",
                                    intent_type="match_request", source="player", status="pending",
                                    created_date="2026-01-04"))
        if case == "no-contract":
            (await db.execute(delete(ContractDB).filter_by(wrestler_id="wrestler"))).rowcount
        if case == "unavailable" and action_type == "open_challenge":
            (await db.get(GameWrestlerDB, "opponent")).is_injured = True
    response = client.post("/game/worlds/world/actions", json={
        "action_type": action_type,
        "action_data": {"wrestler_id": "wrestler"},
    })
    assert response.status_code == 202, response.text
    tick = client.post("/game/worlds/world/tick")
    assert tick.status_code == 200, tick.text
    action = client.get("/game/worlds/world/actions").json()[0]
    if case == "unavailable":
        assert action["status"] == "completed"
        expected = "cooldown" if action_type == "request_match" else "No suitable opponents"
        assert expected in action["result"]["message"]
    else:
        assert action["status"] == "failed"
        assert action["result"]["error"] == "Wrestler has no active contract"
    async with sessions() as db:
        assert (await db.get(WorldDB, "world")).world_config == config


@pytest.mark.parametrize("last_date", [None, "invalid", "2025-12-01"])
async def test_match_request_replaces_expired_or_invalid_history(match_client, last_date):
    client, sessions = match_client
    async with sessions.begin() as db:
        (await db.get(WorldDB, "world")).world_config = {
            "last_match_request_dates": {"wrestler": last_date, "other": "2026-01-04"},
        }
    response = client.post("/game/worlds/world/actions", json={
        "action_type": "request_match", "action_data": {"wrestler_id": "wrestler"},
    })
    assert response.status_code == 202, response.text
    tick = client.post("/game/worlds/world/tick")
    assert tick.status_code == 200, tick.text
    async with sessions() as db:
        assert (await db.get(WorldDB, "world")).world_config["last_match_request_dates"] == {
            "wrestler": "2026-01-05", "other": "2026-01-04",
        }


async def test_match_request_cooldown_survives_booking(match_client):
    client, sessions = match_client
    show_date = datetime(2026, 1, 5) + timedelta(days=zlib.crc32(b"fed") % 7)
    async with sessions.begin() as db:
        (await db.get(WorldDB, "world")).current_game_date = (show_date - timedelta(days=1)).strftime("%Y-%m-%d")
        (await db.get(GameFederationDB, "fed")).is_npc = True
    path = "/game/worlds/world"
    payload = {"action_type": "request_match", "action_data": {"wrestler_id": "wrestler"}}

    def request_and_tick():
        response = client.post(f"{path}/actions", json=payload)
        assert response.status_code == 202, response.text
        tick = client.post(f"{path}/tick")
        assert tick.status_code == 200, tick.text
        actions = client.get(f"{path}/actions")
        assert actions.status_code == 200, actions.text
        action = next(a for a in actions.json() if a["id"] == response.json()["id"])
        assert action["status"] == "completed", action
        print(f"POST actions {response.status_code}; GET actions {actions.status_code}: {action['result']}")
        return action["result"]

    assert request_and_tick()["status"] == "pending"
    async with sessions() as db:
        show = (await db.scalars(select(ShowDB).filter_by(world_id="world"))).one()
        assert show.is_completed
        assert (await db.scalar(select(func.count()).select_from(MatchParticipantDB).filter_by(wrestler_id="wrestler")) or 0) == 1
        assert [r.status for r in await _requests(db)] == ["fulfilled"]
        assert "pending_match_requests" not in (await db.get(WorldDB, "world")).world_config
    assert request_and_tick() == {"message": "Match request on cooldown (6 days remaining)"}
    # A rejected request must not move the cooldown boundary.
    tick = client.post(f"{path}/tick?days=5")
    assert tick.status_code == 200, tick.text
    assert request_and_tick()["status"] == "pending"


async def test_booked_request_is_consumed_before_later_show(match_client, monkeypatch):
    client, sessions = match_client
    monkeypatch.setattr(show_service.random, "random", lambda: 0.99)
    show_day = zlib.crc32(b"fed") % 7
    show_date = datetime(2026, 1, 5) + timedelta(days=show_day)
    pending = {"wrestler_id": "wrestler", "federation_id": "fed", "opponent_id": "opponent",
               "type": "open_challenge", "date": "2026-01-01"}
    unrelated = {"wrestler_id": "elsewhere", "federation_id": "other-fed", "type": "request_match"}
    async with sessions.begin() as db:
        world = await db.get(WorldDB, "world")
        world.current_game_date = (show_date - timedelta(days=1)).strftime("%Y-%m-%d")
        world.world_config = {"difficulty": "normal", "pending_match_requests": [pending, unrelated]}
        (await db.get(GameFederationDB, "fed")).is_npc = True
        (await db.get(GameWrestlerDB, "wrestler")).popularity = 10
        (await db.get(GameWrestlerDB, "opponent")).popularity = 90
        db.add_all(GameWrestlerDB(id=wid, world_id="world", name=wid, popularity=pop)
                   for wid, pop in [("middle-low", 35), ("middle-high", 65)])
        await db.flush()
        db.add_all(ContractDB(world_id="world", federation_id="fed", wrestler_id=wid,
                              start_date="2026-01-01") for wid in ["middle-low", "middle-high"])

    async def has_requested_pair(db, show):
        await db.refresh(show, ["segments"])
        for segment in show.segments:
            if not segment.match_id:
                continue
            ids = {p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=segment.match_id))}
            if ids == {"wrestler", "opponent"}:
                return True
        return False

    tick = client.post("/game/worlds/world/tick")
    assert tick.status_code == 200, tick.text
    async with sessions() as db:
        show = (await db.scalars(select(ShowDB).filter_by(world_id="world"))).one()
        assert show.is_completed
        assert await has_requested_pair(db, show)
        persisted = (await db.get(WorldDB, "world")).world_config
        # The legacy queue entry became a granted request and was booked; the entry
        # pointing outside this world was dropped along with the old key.
        assert persisted == {"difficulty": "normal"}
        [request] = await _requests(db)
        assert (request.intent_type, request.target_wrestler_id, request.status) == (
            "challenge", "opponent", "fulfilled")
        assert request.payload["legacy"] is True and request.payload["show_id"] == show.id
        assert (await db.scalar(select(func.count()).select_from(WrestlerIntentDB)) or 0) == 1

    tick = client.post("/game/worlds/world/tick?days=7")
    assert tick.status_code == 200, tick.text
    async with sessions() as db:
        shows = list((await db.scalars(select(ShowDB).filter_by(world_id="world").order_by(ShowDB.game_date))).all())
        assert len(shows) == 2
        assert shows[1].is_completed
        assert not await has_requested_pair(db, shows[1])
        assert (await db.get(WorldDB, "world")).world_config == persisted


async def test_open_challenge_waits_for_injured_opponent(match_client, monkeypatch):
    client, sessions = match_client
    monkeypatch.setattr(show_service.random, "random", lambda: 0.99)
    path = "/game/worlds/world"
    accepted = client.post(f"{path}/actions", json={
        "action_type": "open_challenge",
        "action_data": {"wrestler_id": "wrestler"},
    })
    assert accepted.status_code == 202, accepted.text
    tick = client.post(f"{path}/tick")
    assert tick.status_code == 200, tick.text
    actions = client.get(f"{path}/actions")
    assert actions.status_code == 200, actions.text
    action = actions.json()[0]
    assert action["status"] == "completed"
    assert action["result"]["opponent_id"] == "opponent"
    print(f"POST {path}/actions -> {accepted.status_code}; GET {path}/actions -> {actions.status_code} "
          f"{action['result']['message']}")

    show_date = datetime(2026, 1, 5) + timedelta(days=zlib.crc32(b"fed") % 7)
    async with sessions.begin() as db:
        world = await db.get(WorldDB, "world")
        [request] = await _requests(db)
        assert (request.status, request.target_wrestler_id) == ("pending", "opponent")
        world.current_game_date = (show_date - timedelta(days=1)).strftime("%Y-%m-%d")
        (await db.get(GameFederationDB, "fed")).is_npc = True
        opponent = await db.get(GameWrestlerDB, "opponent")
        opponent.is_injured = True
        opponent.injury_return_date = (show_date + timedelta(days=1)).strftime("%Y-%m-%d")
        opponent.popularity = 90
        db.add_all(GameWrestlerDB(id=wid, world_id="world", name=wid, popularity=pop)
                   for wid, pop in [("middle-low", 50), ("middle-high", 65)])
        await db.flush()
        db.add_all(ContractDB(world_id="world", federation_id="fed", wrestler_id=wid,
                              start_date="2026-01-01") for wid in ["middle-low", "middle-high"])

    async def show_matches(db, date):
        show = (await db.scalars(select(ShowDB).filter_by(world_id="world", game_date=date))).one()
        assert show.is_completed
        await db.refresh(show, ["segments"])
        return [{p.wrestler_id for p in await db.scalars(select(MatchParticipantDB).filter_by(match_id=segment.match_id))}
                for segment in show.segments if segment.match_id]

    tick = client.post(f"{path}/tick")
    assert tick.status_code == 200, tick.text
    async with sessions() as db:
        matches = await show_matches(db, tick.json()["current_game_date"])
        assert matches and all("opponent" not in pair for pair in matches)
        # Now NPC-run, the booker grants the player's challenge; it waits for the opponent.
        retained = [(r.status, r.target_wrestler_id) for r in await _requests(db)]
    print(f"POST {path}/tick -> {tick.status_code} {tick.json()['current_game_date']}; "
          f"matches={list(map(sorted, matches))}; requests={retained}")

    tick = client.post(f"{path}/tick?days=7")
    assert tick.status_code == 200, tick.text
    async with sessions() as db:
        assert not (await db.get(GameWrestlerDB, "opponent")).is_injured
        matches = await show_matches(db, tick.json()["current_game_date"])
        remaining = [r.status for r in await _requests(db)]
    print(f"POST {path}/tick?days=7 -> {tick.status_code} {tick.json()['current_game_date']}; "
          f"matches={list(map(sorted, matches))}; requests={remaining}")
    assert retained == [("granted", "opponent")]
    assert {"wrestler", "opponent"} in matches
    assert remaining == ["fulfilled"]
