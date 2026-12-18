"""Watching a world without playing in it."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.core_models import PlayerDB, UserDB, WorldDB
from models.db_models import Base

HOST, GUEST, FAN, STRANGER = "host", "guest", "fan", "stranger"


@pytest.fixture
async def world(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST, FAN, STRANGER):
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

            response = as_user(HOST).post("/game/new-game", json={
                "world": {"name": "Rivals", "is_multiplayer": True, "max_players": 2, "world_config": {"seed": 9}},
                "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
            })
            assert response.status_code == 201, response.text
            yield as_user, sessions, response.json()["world_id"], response.json()["federation_id"]
    finally:
        await engine.dispose()


def _invite(as_user, world_id, role, **extra):
    response = as_user(HOST).post(f"/game/worlds/{world_id}/invites", json={"role": role, **extra})
    assert response.status_code == 201, response.text
    assert response.json()["role"] == role
    return response.json()["code"]


def test_a_watch_invite_lets_someone_watch(world):
    as_user, sessions, world_id, _ = world
    code = _invite(as_user, world_id, "watch")
    response = as_user(FAN).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": code})
    assert response.status_code == 201, response.text
    assert response.json()["is_you"] is True
    watched = as_user(FAN).get("/game/watching").json()
    assert [(w["world_id"], w["name"]) for w in watched] == [(world_id, "Rivals")]
    assert [s["user_id"] for s in as_user(HOST).get(f"/game/worlds/{world_id}/spectators").json()] == [FAN]
    assert as_user(FAN).get(f"/game/worlds/{world_id}/spectators").status_code == 404  # the host's list

    again = as_user(FAN).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": code})
    assert again.status_code == 409


def test_invites_are_for_playing_or_watching_not_both(world):
    as_user, sessions, world_id, _ = world
    watch, play = _invite(as_user, world_id, "watch"), _invite(as_user, world_id, "player")
    response = as_user(FAN).post("/game/players", json={
        "world_id": world_id, "player_type": "promoter", "federation_name": "Sneaky", "invite_code": watch,
    })
    assert response.status_code == 403
    assert response.json()["message"] == "That invite is for watching this world, not playing in it."
    response = as_user(FAN).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": play})
    assert response.status_code == 403
    assert "watch invite" in response.json()["message"]
    assert as_user(STRANGER).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": "nope"}).status_code == 403
    assert as_user(HOST).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": watch}).status_code == 409


async def test_watchers_take_no_seat_and_have_no_say(world):
    as_user, sessions, world_id, fed_id = world
    for fan in (FAN, STRANGER):
        code = _invite(as_user, world_id, "watch")
        assert as_user(fan).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": code}).status_code == 201
    # Two watchers in a two-seat world, and the second seat is still free.
    code = _invite(as_user, world_id, "player")
    response = as_user(GUEST).post("/game/players", json={
        "world_id": world_id, "player_type": "promoter", "federation_name": "Guest", "invite_code": code,
    })
    assert response.status_code == 201, response.text

    as_user(HOST).put(f"/game/worlds/{world_id}/turn", json={"tick_mode": "ready"})
    turn = as_user(HOST).get(f"/game/worlds/{world_id}/turn").json()
    assert len(turn["players"]) == 2  # watchers aren't waited on

    fan = as_user(FAN)
    assert fan.get(f"/game/worlds/{world_id}/promotion-war").status_code == 200
    assert fan.get(f"/game/worlds/{world_id}/news").status_code == 200
    assert fan.post(f"/game/worlds/{world_id}/ready", json={}).status_code == 404
    assert fan.post(f"/game/worlds/{world_id}/tick").status_code == 404
    assert fan.get(f"/game/federations/{fed_id}/scouting-shortlist").status_code == 404
    assert fan.get(f"/game/worlds/{world_id}/llm-settings").status_code == 404
    assert fan.get(f"/game/federations/{fed_id}").json()["budget"] is None
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(PlayerDB).filter_by(world_id=world_id)) or 0) == 2


def test_leaving_and_being_removed(world):
    as_user, sessions, world_id, _ = world
    for fan in (FAN, STRANGER):
        code = _invite(as_user, world_id, "watch")
        as_user(fan).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": code})

    assert as_user(STRANGER).delete(f"/game/worlds/{world_id}/spectators/{FAN}").status_code == 404
    assert as_user(FAN).delete(f"/game/worlds/{world_id}/spectators/{FAN}").status_code == 204
    assert as_user(FAN).get("/game/watching").json() == []
    assert as_user(HOST).delete(f"/game/worlds/{world_id}/spectators/{STRANGER}").status_code == 204
    assert as_user(HOST).get(f"/game/worlds/{world_id}/spectators").json() == []
    assert as_user(HOST).delete(f"/game/worlds/{world_id}/spectators/{STRANGER}").status_code == 404


async def test_a_checkpoint_branch_starts_with_no_watchers(world):
    as_user, sessions, world_id, _ = world
    code = _invite(as_user, world_id, "watch")
    as_user(FAN).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": code})
    snap = as_user(HOST).post("/game/snapshots", json={"world_id": world_id, "name": "start"}).json()
    branch = as_user(HOST).post("/game/snapshots/restore", json={
        "snapshot_id": snap["snapshot_id"], "create_new_world": True,
    })
    assert branch.status_code in (200, 201), branch.text
    new_world = branch.json()["world_id"]
    assert as_user(HOST).get(f"/game/worlds/{new_world}/spectators").json() == []
    async with sessions() as db:
        assert await db.get(WorldDB, new_world) is not None
    assert [w["world_id"] for w in as_user(FAN).get("/game/watching").json()] == [world_id]
