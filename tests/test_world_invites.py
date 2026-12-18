"""Hosts and invites: only the host, or someone with the host's code, can join a world."""

from tests.conftest import make_test_async_engine
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service
from game_service.snapshot_service import create_snapshot, restore_snapshot
from game_service.world_service import create_world, create_player
from models.core_models import PlayerDB, UserDB, WorldDB, WorldInviteDB
from models.db_models import Base

HOST, GUEST, THIRD, ADMIN = "host", "guest", "third", "admin"


@pytest.fixture
async def api(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST, THIRD, ADMIN):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user,
        lambda: TokenData(user_id=who["id"], role="admin" if who["id"] == ADMIN else "player"),
    )
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        await engine.dispose()


def _hosted_world(as_user, max_players=4):
    response = as_user(HOST).post("/game/new-game", json={
        "world": {"name": "Rivals", "is_multiplayer": True, "max_players": max_players},
        "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
    })
    assert response.status_code == 201, response.text
    return response.json()["world_id"]


def _join(as_user, user_id, world_id, code=None, name="Guest Wrestling"):
    body = {"world_id": world_id, "player_type": "promoter", "federation_name": name}
    if code is not None:
        body["invite_code"] = code
    return as_user(user_id).post("/game/players", json=body)


def _invite(as_user, world_id, **options):
    response = as_user(HOST).post(f"/game/worlds/{world_id}/invites", json=options)
    assert response.status_code == 201, response.text
    return response.json()


def test_the_world_creator_is_its_host(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    assert as_user(HOST).get(f"/game/worlds/{world_id}").json()["host_user_id"] == HOST

    response = as_user(GUEST).post("/game/worlds", json={"name": "Empty", "is_multiplayer": True, "max_players": 2})
    assert response.json()["host_user_id"] == GUEST


async def test_joining_without_an_invite_is_refused(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)

    response = _join(as_user, GUEST, world_id)
    assert response.status_code == 403
    assert "invite" in response.json()["message"].lower()
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(PlayerDB).filter_by(world_id=world_id)) or 0) == 1


def test_a_good_invite_lets_one_person_in(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    invite = _invite(as_user, world_id)
    assert invite["state"] == "open" and invite["max_uses"] == 1 and invite["uses"] == 0

    response = _join(as_user, GUEST, world_id, invite["code"])
    assert response.status_code == 201, response.text
    assert response.json()["federation_id"]

    response = _join(as_user, THIRD, world_id, invite["code"], name="Third Wrestling")
    assert response.status_code == 403
    assert response.json()["message"] == "That invite has already been used."

    listed = as_user(HOST).get(f"/game/worlds/{world_id}/invites").json()
    assert [(i["uses"], i["state"]) for i in listed] == [(1, "used")]


async def test_a_refused_join_does_not_use_up_the_invite(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user, max_players=1)
    invite = _invite(as_user, world_id)

    response = _join(as_user, GUEST, world_id, invite["code"])
    assert response.status_code == 400
    assert response.json()["message"] == "World is full"
    async with sessions() as db:
        assert (await db.get(WorldInviteDB, invite["id"])).uses == 0


async def test_a_shared_invite_counts_each_use(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    invite = _invite(as_user, world_id, max_uses=2)

    assert _join(as_user, GUEST, world_id, invite["code"]).status_code == 201
    assert _join(as_user, THIRD, world_id, invite["code"], name="Third Wrestling").status_code == 201
    async with sessions() as db:
        assert (await db.get(WorldInviteDB, invite["id"])).uses == 2


async def test_expired_and_revoked_invites_are_refused(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    expired, revoked = _invite(as_user, world_id), _invite(as_user, world_id)
    async with sessions.begin() as db:
        (await db.get(WorldInviteDB, expired["id"])).expires_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=1)
    response = as_user(HOST).delete(f"/game/worlds/{world_id}/invites/{revoked['id']}")
    assert response.status_code == 200 and response.json()["state"] == "revoked"

    response = _join(as_user, GUEST, world_id, expired["code"])
    assert (response.status_code, response.json()["message"]) == (403, "That invite has expired.")
    response = _join(as_user, GUEST, world_id, revoked["code"])
    assert (response.status_code, response.json()["message"]) == (403, "That invite was cancelled by the host.")


def test_an_invite_only_opens_its_own_world(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    other = as_user(THIRD).post("/game/new-game", json={
        "world": {"name": "Elsewhere", "is_multiplayer": True, "max_players": 2},
        "player": {"player_type": "promoter", "federation_name": "Elsewhere Wrestling"},
    }).json()["world_id"]
    invite = _invite(as_user, world_id)

    response = _join(as_user, GUEST, other, invite["code"])
    assert (response.status_code, response.json()["message"]) == (403, "That invite code isn't for this world.")


def test_only_the_host_or_an_admin_manages_invites(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    invite = _invite(as_user, world_id)
    assert _join(as_user, GUEST, world_id, invite["code"]).status_code == 201

    for user in (GUEST, THIRD):
        client = as_user(user)
        assert client.post(f"/game/worlds/{world_id}/invites", json={}).status_code == 404
        assert client.get(f"/game/worlds/{world_id}/invites").status_code == 404
        assert client.delete(f"/game/worlds/{world_id}/invites/{invite['id']}").status_code == 404

    assert as_user(ADMIN).get(f"/game/worlds/{world_id}/invites").status_code == 200


def test_invite_options_are_bounded(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    client = as_user(HOST)
    assert client.post(f"/game/worlds/{world_id}/invites", json={"expires_in_days": 31}).status_code == 422
    assert client.post(f"/game/worlds/{world_id}/invites", json={"max_uses": 0}).status_code == 422
    assert client.delete(f"/game/worlds/{world_id}/invites/nope").status_code == 404


async def test_the_first_person_into_an_unhosted_world_becomes_its_host(api):
    as_user, sessions = api
    async with sessions() as db:
        world = await create_world(db, "Legacy", is_multiplayer=True, max_players=2)
        world_id = world.id

    assert _join(as_user, GUEST, world_id).status_code == 201
    async with sessions() as db:
        assert (await db.get(WorldDB, world_id)).host_user_id == GUEST
    assert _join(as_user, THIRD, world_id, name="Third Wrestling").status_code == 403


async def test_checkpoints_keep_invites_and_hosts_with_the_live_world(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    invite = _invite(as_user, world_id)
    assert _join(as_user, GUEST, world_id, invite["code"]).status_code == 201

    async with sessions() as db:
        snapshot = await create_snapshot(db, world_id, name="before")
        guest = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=GUEST))).one()
        branch = await restore_snapshot(db, snapshot["data"], create_new_world=True, branch_player=guest)
        assert (await db.get(WorldDB, branch["world_id"])).host_user_id == GUEST
        assert (await db.scalar(select(func.count()).select_from(WorldInviteDB).filter_by(world_id=branch["world_id"])) or 0) == 0

        await restore_snapshot(db, snapshot["data"], target_world_id=world_id, create_new_world=False)
        assert (await db.get(WorldDB, world_id)).host_user_id == HOST
        assert (await db.scalar(select(func.count()).select_from(WorldInviteDB).filter_by(world_id=world_id)) or 0) == 1


async def test_trusted_services_can_still_add_players_directly(api):
    """Game setup code inside the server isn't a stranger joining, so it needs no invite."""
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    async with sessions() as db:
        player = await create_player(db, GUEST, world_id, "promoter", federation_name="Seeded Rival")
        assert player.federation_id
        assert invite_service.is_host(await db.get(WorldDB, world_id), HOST)


def test_an_invite_link_shows_its_world_without_using_the_invite(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    code = _invite(as_user, world_id)["code"]

    preview = as_user(GUEST).get(f"/game/invites/{code}")
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["world_id"] == world_id
    assert body["world_name"] == "Rivals"
    assert body["role"] == "player"
    assert body["state"] == "open"
    assert body["you"] is None
    # Looking twice leaves the single use for the real join.
    assert as_user(GUEST).get(f"/game/invites/{code}").json()["state"] == "open"
    assert _join(as_user, GUEST, world_id, code).status_code == 201

    after = as_user(GUEST).get(f"/game/invites/{code}").json()
    assert after["state"] == "used"
    assert after["you"] == "player"
    assert as_user(HOST).get(f"/game/invites/{code}").json()["you"] == "host"


def test_an_invite_link_reports_watch_invites_and_bad_codes(api):
    as_user, sessions = api
    world_id = _hosted_world(as_user)
    code = _invite(as_user, world_id, role="watch")["code"]

    assert as_user(THIRD).get(f"/game/invites/{code}").json()["role"] == "watch"
    assert as_user(THIRD).post(f"/game/worlds/{world_id}/spectators", json={"invite_code": code}).status_code == 201
    assert as_user(THIRD).get(f"/game/invites/{code}").json()["you"] == "watching"

    missing = as_user(THIRD).get("/game/invites/not-a-real-code")
    assert missing.status_code == 404
    assert "invite link" in missing.json()["message"]
