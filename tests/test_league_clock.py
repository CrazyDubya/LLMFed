"""League clock: a shared world moves on at a real-time deadline, with autopilot for absent promoters."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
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
def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")  # the test runs deadlines itself
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (HOST, GUEST):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        engine.dispose()


def _shared_world(as_user, sessions, mode=None):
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
    with sessions.begin() as db:
        world = db.get(WorldDB, world_id)
        guest = db.query(PlayerDB).filter_by(world_id=world_id, user_id=GUEST).one()
        for w in get_free_agents(db, world_id)[:10]:
            db.add(ContractDB(world_id=world_id, wrestler_id=w.id, federation_id=guest.federation_id,
                              status="active", start_date=world.current_game_date, salary_weekly=500))
    return world_id


def _guest(db, world_id):
    return db.query(PlayerDB).filter_by(world_id=world_id, user_id=GUEST).one()


def _later(hours):
    return datetime.now(timezone.utc) + timedelta(hours=hours)


def test_only_the_host_of_a_shared_world_sets_the_clock(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions)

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


def test_nothing_moves_before_the_deadline_or_with_the_clock_off(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions)
    with sessions() as db:
        assert league_clock.run_due(db, now=_later(48)) == {}  # off
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 24})
    with sessions() as db:
        assert league_clock.run_due(db, now=_later(23)) == {}
        assert db.get(WorldDB, world_id).current_tick == 0


def test_at_the_deadline_autopilot_covers_the_absent_promoter_and_the_world_moves(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 24, "days": 7})
    with sessions.begin() as db:
        world = db.get(WorldDB, world_id)
        guest = _guest(db, world_id)
        show = show_service.create_show(db, world_id, guest.federation_id, "Guest Weekly",
                                        game_date=league_clock._date_plus(world.current_game_date, 3))
        roster = [c.wrestler_id for c in db.query(ContractDB).filter_by(federation_id=guest.federation_id)]
        intent = intent_service.create_intent(db, world_id, roster[0], "match_request", world.current_game_date,
                                              federation_id=guest.federation_id, source="player",
                                              enforce_caps=False)
        show_id, intent_id = show.id, intent.id
        # The guest looked at the world just now.
        guest.last_seen_tick = world.current_tick
        start_date = world.current_game_date

    later = _later(25)
    with sessions() as db:
        results = league_clock.run_due(db, now=later)
    assert list(results) == [world_id]

    with sessions() as db:
        world = db.get(WorldDB, world_id)
        assert world.current_tick == 7
        assert world.current_game_date == league_clock._date_plus(start_date, 7)
        assert db.query(ShowSegmentDB).filter_by(show_id=show_id).count() > 0
        assert db.get(WrestlerIntentDB, intent_id).status != "pending"
        clock = league_clock.status(world, now=later)
        assert clock["seconds_left"] == 24 * 3600  # restarted from the deadline run

    digest = as_user(GUEST).get(f"/game/worlds/{world_id}/digest").json()
    done = digest["sections"]["done_for_you"]["lines"]
    assert any(line.startswith("Booked Guest Weekly") for line in done)
    assert any(line.startswith(("Granted", "Turned down")) for line in done)
    assert "autopilot handled" in digest["opener"] or digest["written_by_ai"]


def test_a_promoter_who_marked_ready_is_left_alone(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions, "ready")
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True})
    with sessions.begin() as db:
        world = db.get(WorldDB, world_id)
        guest = _guest(db, world_id)
        show = show_service.create_show(db, world_id, guest.federation_id, "Guest Weekly",
                                        game_date=league_clock._date_plus(world.current_game_date, 2))
        show_id = show.id
    response = as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={"days": 7})
    assert response.status_code == 200 and response.json()["advanced"] is False

    with sessions() as db:
        world = db.get(WorldDB, world_id)
        done = league_clock.autopilot(db, world, 7)
        guest_fed = _guest(db, world_id).federation_id
        assert guest_fed not in done
        assert db.query(ShowSegmentDB).filter_by(show_id=show_id).count() == 0
        db.rollback()


def test_autopilot_signs_and_releases_nobody(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True})
    with sessions() as db:
        world = db.get(WorldDB, world_id)
        before = sorted((c.wrestler_id, c.federation_id, c.status) for c in db.query(ContractDB).filter_by(
            world_id=world_id))
        league_clock.autopilot(db, world, 7)
        after = sorted((c.wrestler_id, c.federation_id, c.status) for c in db.query(ContractDB).filter_by(
            world_id=world_id))
        assert before == after
        db.rollback()


def test_moving_the_world_sooner_restarts_the_clock(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True, "every_hours": 24})
    with sessions.begin() as db:
        world = db.get(WorldDB, world_id)
        # Pretend the deadline is an hour away.
        world.world_config = {**world.world_config, "league_clock": {
            **world.world_config["league_clock"], "next_at": _later(1).isoformat()}}
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    with sessions() as db:
        clock = league_clock.status(db.get(WorldDB, world_id))
        assert clock["seconds_left"] > 23 * 3600


def test_turning_the_clock_off_stops_it(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, sessions)
    as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": True})
    turn = as_user(HOST).put(f"/game/worlds/{world_id}/league-clock", json={"on": False}).json()
    assert turn["league_clock"]["on"] is False and turn["league_clock"]["seconds_left"] is None
    with sessions() as db:
        assert league_clock.run_due(db, now=_later(100)) == {}


def test_bookable_preserves_drafted_angle_and_surprise_segments():
    angle = league_clock._bookable({
        "kind": "angle",
        "angle_kind": "attack",
        "wrestler_id": "w1",
        "wrestler_name": "Alpha",
        "target_wrestler_id": "w2",
        "target_wrestler_name": "Beta",
        "surprise": True,
        "surprise_type": "debut",
        "reason": "Surprise debut.",
    })
    assert angle == {
        "kind": "angle",
        "angle_kind": "attack",
        "wrestler_id": "w1",
        "target_wrestler_id": "w2",
        "surprise": True,
    }