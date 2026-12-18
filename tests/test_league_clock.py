"""League clock: a shared world moves on at a real-time deadline, with autopilot for absent promoters."""

from tests.conftest import make_test_async_engine
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import intent_service, league_clock, show_service
from game_service.world_service import get_free_agents
from models.core_models import PlayerDB, UserDB, WorldDB
from models.db_models import Base
from models.game_models import ContractDB, ShowSegmentDB
from models.intent_models import WrestlerIntentDB

HOST, GUEST = "host", "guest"


@pytest.fixture
async def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")  # the test runs deadlines itself
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        await engine.dispose()


async def _shared_world(as_user, sessions, mode=None):
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "League", "is_multiplayer": True, "max_players": 2, "world_config": {"seed": 8}},
        "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
    })
    assert response.status_code == 201, response.text
    world_id = response.json()["world_id"]
    code = as_user(HOST).post(f"/game/worlds/{world_id}/invites", json={}).json()["code"]
    response = as_user(GUEST).post("/game/players", json={
        "world_id": world_id, "player_type": "promoter", "federation_name": "Guest Wrestling", "invite_code": code,
    })
    assert response.status_code == 201, response.text
    if mode:
        assert as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": mode}).status_code == 200
    # Give the guest a roster to book.
    async with sessions.begin() as db:
        world = await db.get(WorldDB, world_id)
        guest = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=GUEST))).one()
        for w in (await get_free_agents(db, world_id))[:10]:
            db.add(ContractDB(world_id=world_id, wrestler_id=w.id, federation_id=guest.federation_id,
                              status="active", start_date=world.current_game_date, salary_weekly=500))
    return world_id


async def _guest(db, world_id):
    return (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=GUEST))).one()


def _later(hours):
    return datetime.now(timezone.utc) + timedelta(hours=hours)


async def test_only_the_host_of_a_shared_world_sets_the_clock(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions)

    assert as_user(GUEST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True}).status_code == 403
    bad = as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 0})
    assert bad.status_code == 422
    turn = as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True}).json()
    clock = turn["league_clock"]
    assert clock["on"] is True and clock["every_hours"] == 24 and clock["days"] == 7
    assert 86000 < clock["seconds_left"] <= 86400
    assert as_user(GUEST).get(f"/game/worlds/{world_id}/turn").json()["league_clock"]["on"] is True

    solo = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Solo"}, "player": {"player_type": "promoter", "federation_name": "Solo"},
    }).json()["world_id"]
    assert as_user(HOST).put(f"/game/worlds/{solo}/league-clock", json={"on": True}).status_code == 400


async def test_nothing_moves_before_the_deadline_or_with_the_clock_off(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions)
    async with sessions() as db:
        assert await league_clock.run_due(db, now=_later(48)) == {}  # off
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 24})
    async with sessions() as db:
        assert await league_clock.run_due(db, now=_later(23)) == {}
        assert (await db.get(WorldDB, world_id)).current_tick == 0


async def test_at_the_deadline_autopilot_covers_the_absent_promoter_and_the_world_moves(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 24, "days": 7})
    async with sessions.begin() as db:
        world = await db.get(WorldDB, world_id)
        guest = await _guest(db, world_id)
        show = await show_service.create_show(db, world_id, guest.federation_id, "Guest Weekly",
                                        game_date=league_clock._date_plus(world.current_game_date, 3))
        roster = [c.wrestler_id for c in await db.scalars(select(ContractDB).filter_by(federation_id=guest.federation_id))]
        intent = await intent_service.create_intent(db, world_id, roster[0], "match_request", world.current_game_date,
                                              federation_id=guest.federation_id, source="player",
                                              enforce_caps=False)
        show_id, intent_id = show.id, intent.id
        # The guest looked at the world just now.
        guest.last_seen_tick = world.current_tick
        start_date = world.current_game_date

    later = _later(25)
    async with sessions() as db:
        results = await league_clock.run_due(db, now=later)
    assert list(results) == [world_id]

    async with sessions() as db:
        world = await db.get(WorldDB, world_id)
        assert world.current_tick == 7
        assert world.current_game_date == league_clock._date_plus(start_date, 7)
        assert (await db.scalar(select(func.count()).select_from(ShowSegmentDB).filter_by(show_id=show_id)) or 0) > 0
        assert (await db.get(WrestlerIntentDB, intent_id)).status != "pending"
        clock = league_clock.status(world, now=later)
        assert clock["seconds_left"] == 24 * 3600  # restarted from the deadline run

    digest = as_user(GUEST).get(f"/game/worlds/{world_id}/digest").json()
    done = digest["sections"]["done_for_you"]["lines"]
    assert any(line.startswith("Booked Guest Weekly") for line in done)
    assert any(line.startswith(("Granted", "Turned down")) for line in done)
    assert "autopilot handled" in digest["opener"] or digest["written_by_ai"]


async def test_a_promoter_who_marked_ready_is_left_alone(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions, "ready")
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True})
    async with sessions.begin() as db:
        world = await db.get(WorldDB, world_id)
        guest = await _guest(db, world_id)
        show = await show_service.create_show(db, world_id, guest.federation_id, "Guest Weekly",
                                        game_date=league_clock._date_plus(world.current_game_date, 2))
        show_id = show.id
    response = as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={"days": 7})
    assert response.status_code == 200 and response.json()["advanced"] is False

    async with sessions() as db:
        world = await db.get(WorldDB, world_id)
        done = await league_clock.autopilot(db, world, 7)
        guest_fed = (await _guest(db, world_id)).federation_id
        assert guest_fed not in done
        assert (await db.scalar(select(func.count()).select_from(ShowSegmentDB).filter_by(show_id=show_id)) or 0) == 0
        await db.rollback()


async def test_autopilot_signs_and_releases_nobody(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True})
    async with sessions() as db:
        world = await db.get(WorldDB, world_id)
        before = sorted((c.wrestler_id, c.federation_id, c.status) for c in await db.scalars(select(ContractDB).filter_by(world_id=world_id)))
        await league_clock.autopilot(db, world, 7)
        after = sorted((c.wrestler_id, c.federation_id, c.status) for c in await db.scalars(select(ContractDB).filter_by(world_id=world_id)))
        assert before == after
        await db.rollback()


async def test_moving_the_world_sooner_restarts_the_clock(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 24})
    async with sessions.begin() as db:
        world = await db.get(WorldDB, world_id)
        # Pretend the deadline is an hour away.
        world.world_config = {**world.world_config, "league_clock": {
            **world.world_config["league_clock"], "next_at": _later(1).isoformat()}}
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    async with sessions() as db:
        clock = league_clock.status(await db.get(WorldDB, world_id))
        assert clock["seconds_left"] > 23 * 3600


async def test_turning_the_clock_off_stops_it(api):
    as_user, sessions = api
    world_id = await _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True})
    turn = as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": False}).json()
    assert turn["league_clock"]["on"] is False and turn["league_clock"]["seconds_left"] is None
    async with sessions() as db:
        assert await league_clock.run_due(db, now=_later(100)) == {}
