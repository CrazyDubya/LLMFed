"""Who advances the day in a shared world: the host, or a ready check."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import auto_scheduler as auto_scheduler_module
from models.core_models import UserDB, WorldDB
from models.db_models import Base

HOST, GUEST, OUTSIDER = "host", "guest", "outsider"


@pytest.fixture
async def api(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST, OUTSIDER):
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


def _shared_world(as_user, mode=None):
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Rivals", "is_multiplayer": True, "max_players": 2, "world_config": {"seed": 5}},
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
    return world_id


async def _tick(sessions, world_id):
    async with sessions() as db:
        return (await db.get(WorldDB, world_id)).current_tick


def test_a_single_player_world_advances_as_before(api):
    as_user, sessions = api
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Solo"}, "player": {"player_type": "promoter", "federation_name": "Solo"},
    })
    world_id = response.json()["world_id"]
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    turn = as_user(HOST).get(f"/game/worlds/{world_id}/turn").json()
    assert turn["shared"] is False and turn["can_advance"] is True
    assert as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "ready"}).status_code == 400


async def test_only_the_host_advances_a_shared_world(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)

    response = as_user(GUEST).post(f"/game/worlds/{world_id}/tick")
    assert response.status_code == 403
    assert response.json()["message"] == "Only the host can advance this world."
    assert await _tick(sessions, world_id) == 0

    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    assert await _tick(sessions, world_id) == 1


def test_the_turn_shows_who_hosts_and_who_is_ready(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)

    turn = as_user(GUEST).get(f"/game/worlds/{world_id}/turn").json()
    assert turn["tick_mode"] == "host" and turn["shared"] is True
    assert turn["is_host"] is False and turn["can_advance"] is False
    assert [(p["name"], p["is_host"], p["is_you"]) for p in turn["players"]] == [
        ("Host Wrestling", True, False), ("Guest Wrestling", False, True),
    ]
    assert as_user(OUTSIDER).get(f"/game/worlds/{world_id}/turn").status_code == 404


def test_only_the_host_picks_the_mode(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)

    response = as_user(GUEST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "ready"})
    assert response.status_code == 403
    assert as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "sometimes"}).status_code == 422
    turn = as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "ready"}).json()
    assert turn["tick_mode"] == "ready"


async def test_the_day_moves_on_once_everyone_is_ready(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, "ready")

    response = as_user(GUEST).post(f"/game/worlds/{world_id}/tick")
    assert response.status_code == 403
    assert response.json()["message"].endswith("Mark yourself ready instead.")

    first = as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={"days": 2}).json()
    assert first["advanced"] is False and first["turn"]["you_are_ready"] is True
    assert [p["ready"] for p in first["turn"]["players"]] == [False, True]
    assert await _tick(sessions, world_id) == 0

    last = as_user(HOST).post(f"/game/worlds/{world_id}/ready", json={"days": 5}).json()
    assert last["advanced"] is True
    assert last["tick"]["current_tick"] == 2  # the fewest days anyone asked for
    assert await _tick(sessions, world_id) == 2
    assert not any(p["ready"] for p in last["turn"]["players"])


async def test_taking_back_a_ready_mark_holds_the_day(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, "ready")

    as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={})
    turn = as_user(GUEST).delete(f"/game/worlds/{world_id}/ready").json()
    assert turn["you_are_ready"] is False
    assert as_user(HOST).post(f"/game/worlds/{world_id}/ready", json={}).json()["advanced"] is False
    assert await _tick(sessions, world_id) == 0


def test_the_host_can_move_on_without_waiting_and_marks_then_lapse(api):
    as_user, sessions = api
    world_id = _shared_world(as_user, "ready")

    as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={})
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    turn = as_user(GUEST).get(f"/game/worlds/{world_id}/turn").json()
    assert turn["current_tick"] == 1 and turn["you_are_ready"] is False


def test_a_ready_check_needs_ready_mode(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    response = as_user(GUEST).post(f"/game/worlds/{world_id}/ready", json={})
    assert response.status_code == 409
    assert as_user(OUTSIDER).post(f"/game/worlds/{world_id}/ready", json={}).status_code == 404


def test_shared_world_controls_are_for_the_host(api):
    as_user, sessions = api
    world_id = _shared_world(as_user)
    host = as_user(HOST)
    snap = host.post("/game/snapshots", json={"world_id": world_id, "name": "start"})
    assert snap.status_code == 201, snap.text
    snapshot_id = snap.json()["snapshot_id"]

    guest = as_user(GUEST)
    refused = [
        guest.post("/game/snapshots", json={"world_id": world_id, "name": "mine"}),
        guest.post("/game/snapshots/restore", json={"snapshot_id": snapshot_id, "create_new_world": True}),
        guest.post("/game/snapshots/restore", json={"snapshot_id": snapshot_id, "create_new_world": False}),
        guest.delete(f"/game/snapshots/{snapshot_id}"),
        guest.put(f"/game/worlds/{world_id}/llm-settings", json={"mode": "key_moments"}),
        guest.post(f"/scheduler/pause/{world_id}"),
        guest.post(f"/scheduler/resume/{world_id}"),
    ]
    assert [r.status_code for r in refused] == [403] * len(refused)
    assert all(r.json()["message"].startswith("Only the host can") for r in refused)
    assert guest.get("/game/snapshots", params={"world_id": world_id}).status_code == 200

    host = as_user(HOST)
    assert host.put(f"/game/worlds/{world_id}/llm-settings", json={"mode": "key_moments"}).status_code == 200
    assert host.post(f"/scheduler/pause/{world_id}").status_code == 200
    assert host.post(f"/scheduler/resume/{world_id}").status_code == 200
    assert host.delete(f"/game/snapshots/{snapshot_id}").status_code == 204


async def test_the_auto_ticker_leaves_ready_check_worlds_to_their_players(api, monkeypatch):
    as_user, sessions = api
    waiting = _shared_world(as_user, "ready")
    response = as_user(OUTSIDER).post("/game/new-game", json={
        "world": {"name": "Clockwork"}, "player": {"player_type": "promoter", "federation_name": "Clock"},
    })
    clocked = response.json()["world_id"]

    monkeypatch.setattr(auto_scheduler_module, "AsyncSessionLocal", sessions)
    results = await auto_scheduler_module.AutoScheduler()._tick_worlds()
    assert clocked in results and waiting not in results
    assert await _tick(sessions, waiting) == 0
