"""HTTP tests for world access on snapshot and manual tick routes."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service.world_ticker import WorldTicker
from models.db_models import Base
from models.game_models import PlayerDB, UserDB, WorldDB


SNAPSHOTS = "/game/snapshots"


@pytest_asyncio.fixture
async def snapshot_client(tmp_path, monkeypatch):
    db_path = tmp_path / "snapshots.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        headers = {}
        for username in ("owner", "other"):
            user = UserDB(id=username, username=username, email=f"{username}@example.test", password_hash="unused")
            world = WorldDB(id=f"{username}-world", name=f"{username}'s world")
            db.add_all([user, world])
            db.flush()
            db.add(PlayerDB(user_id=user.id, world_id=world.id, player_type="promoter"))
            headers[username] = {"Authorization": f"Bearer {create_access_token({'sub': user.id})}"}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
        yield client, headers
    await auth_engine.dispose()
    engine.dispose()


def _create_snapshot(client, headers, world_id):
    response = client.post(SNAPSHOTS, json={"world_id": world_id}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["snapshot_id"]


def test_create_snapshot_requires_world_access(snapshot_client):
    client, headers = snapshot_client
    _create_snapshot(client, headers["owner"], "owner-world")
    response = client.post(SNAPSHOTS, json={"world_id": "owner-world"}, headers=headers["other"])
    assert response.status_code == 404


def test_filtered_snapshot_list_requires_world_access(snapshot_client):
    client, headers = snapshot_client
    snapshot_id = _create_snapshot(client, headers["owner"], "owner-world")
    params = {"world_id": "owner-world"}
    response = client.get(SNAPSHOTS, params=params, headers=headers["owner"])
    assert response.status_code == 200
    assert [row["snapshot_id"] for row in response.json()] == [snapshot_id]
    response = client.get(SNAPSHOTS, params=params, headers=headers["other"])
    assert response.status_code == 404


def test_unfiltered_snapshot_list_returns_only_accessible_worlds(snapshot_client):
    client, headers = snapshot_client
    owner_id = _create_snapshot(client, headers["owner"], "owner-world")
    other_id = _create_snapshot(client, headers["other"], "other-world")
    for username, snapshot_id in (("owner", owner_id), ("other", other_id)):
        response = client.get(SNAPSHOTS, headers=headers[username])
        assert response.status_code == 200
        assert [row["snapshot_id"] for row in response.json()] == [snapshot_id]


@pytest.mark.parametrize("create_new_world", [True, False], ids=["branch", "overwrite"])
def test_restore_snapshot_requires_world_access(snapshot_client, create_new_world):
    client, headers = snapshot_client
    snapshot_id = _create_snapshot(client, headers["owner"], "owner-world")
    payload = {"snapshot_id": snapshot_id, "create_new_world": create_new_world}
    response = client.post(f"{SNAPSHOTS}/restore", json=payload, headers=headers["owner"])
    assert response.status_code == 200, response.text
    assert response.json()["is_branch"] is create_new_world
    response = client.post(f"{SNAPSHOTS}/restore", json=payload, headers=headers["other"])
    assert response.status_code == 404


@pytest.mark.parametrize("foreign_side", ["snapshot_a", "snapshot_b"])
def test_compare_snapshots_requires_access_to_both_worlds(snapshot_client, foreign_side):
    client, headers = snapshot_client
    owner_id = _create_snapshot(client, headers["owner"], "owner-world")
    other_id = _create_snapshot(client, headers["other"], "other-world")
    params = {"snapshot_a": other_id, "snapshot_b": other_id}
    response = client.get(f"{SNAPSHOTS}/compare", params=params, headers=headers["other"])
    assert response.status_code == 200, response.text
    params[foreign_side] = owner_id
    response = client.get(f"{SNAPSHOTS}/compare", params=params, headers=headers["other"])
    assert response.status_code == 404


@pytest.mark.parametrize("days", [1, 0])
def test_manual_tick_requires_world_access(snapshot_client, monkeypatch, days):
    client, headers = snapshot_client
    path = "/game/worlds/owner-world"
    before = client.get(path, headers=headers["owner"]).json()

    def unexpected_tick(*args, **kwargs):
        raise AssertionError("A non-member must not run the world ticker")

    monkeypatch.setattr(WorldTicker, "tick", unexpected_tick)
    response = client.post(f"{path}/tick", params={"days": days}, headers=headers["other"])

    assert response.status_code == 404, response.text
    assert response.json()["message"] == "No player in this world"
    after = client.get(path, headers=headers["owner"]).json()
    assert after["current_game_date"] == before["current_game_date"]
    assert after["current_tick"] == before["current_tick"]


def test_manual_tick_advances_world_for_member(snapshot_client):
    client, headers = snapshot_client
    path = "/game/worlds/owner-world"
    response = client.post(f"{path}/tick", headers=headers["owner"])

    assert response.status_code == 200, response.text
    assert response.json()["current_game_date"] == "2026-01-02"
    assert response.json()["current_tick"] == 1
    world = client.get(path, headers=headers["owner"]).json()
    assert world["current_game_date"] == "2026-01-02"
    assert world["current_tick"] == 1


def test_named_checkpoint_survives_restart_and_opens_playable_branch(tmp_path, monkeypatch):
    from models.game_models import GameFederationDB

    db_path = tmp_path / "restart.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)

    with sessions.begin() as db:
        user = UserDB(id="u1", username="owner", email="owner@example.test", password_hash="unused")
        world = WorldDB(id="w1", name="Main Timeline")
        fed = GameFederationDB(id="f1", world_id="w1", name="Apex Wrestling", short_name="AW", is_npc=False)
        db.add_all([user, world, fed])
        db.flush()
        db.add(PlayerDB(user_id="u1", world_id="w1", player_type="promoter", federation_id="f1"))
        headers = {"Authorization": f"Bearer {create_access_token({'sub': 'u1'})}"}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)

    try:
        # Process 1: save a named checkpoint and advance original world
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client1:
            created = client1.post(
                SNAPSHOTS,
                json={"world_id": "w1", "name": "Before SummerSlam", "description": "Risky main event"},
                headers=headers,
            )
            assert created.status_code == 201, created.text
            meta = created.json()
            assert meta["name"] == "Before SummerSlam"
            snapshot_id = meta["snapshot_id"]

            tick_orig = client1.post("/game/worlds/w1/tick", headers=headers)
            assert tick_orig.status_code == 200, tick_orig.text
            assert tick_orig.json()["current_game_date"] == "2026-01-02"

        # Simulate process restart: open a brand-new client against the same DB
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client2:
            listed = client2.get(SNAPSHOTS, params={"world_id": "w1"}, headers=headers)
            assert listed.status_code == 200, listed.text
            assert [(row["snapshot_id"], row["name"]) for row in listed.json()] == [
                (snapshot_id, "Before SummerSlam")
            ]

            restored = client2.post(
                f"{SNAPSHOTS}/restore",
                json={"snapshot_id": snapshot_id, "create_new_world": True},
                headers=headers,
            )
            assert restored.status_code == 200, restored.text
            body = restored.json()
            assert body["is_branch"] is True
            branch_id = body["world_id"]
            assert branch_id != "w1"
            assert body["game_date"] == "2026-01-01"
            assert body["player"] is not None
            assert body["player"]["world_id"] == branch_id
            assert body["player"]["federation_id"] not in (None, "f1")

            # Branch is immediately playable as the caller's promoter
            my_player = client2.get(f"/game/worlds/{branch_id}/my-player", headers=headers)
            assert my_player.status_code == 200, my_player.text
            assert my_player.json()["federation_id"] == body["player"]["federation_id"]

            tick_branch = client2.post(f"/game/worlds/{branch_id}/tick", headers=headers)
            assert tick_branch.status_code == 200, tick_branch.text
            assert tick_branch.json()["current_game_date"] == "2026-01-02"

            # Original world was not modified by branching or ticking the branch
            orig_player = client2.get("/game/worlds/w1/my-player", headers=headers)
            assert orig_player.status_code == 200
            assert orig_player.json()["federation_id"] == "f1"
    finally:
        import asyncio
        asyncio.run(auth_engine.dispose())
        engine.dispose()


def test_delete_snapshot_requires_world_access(snapshot_client):
    client, headers = snapshot_client
    snapshot_id = _create_snapshot(client, headers["owner"], "owner-world")

    denied = client.delete(f"{SNAPSHOTS}/{snapshot_id}", headers=headers["other"])
    assert denied.status_code == 404

    deleted = client.delete(f"{SNAPSHOTS}/{snapshot_id}", headers=headers["owner"])
    assert deleted.status_code == 204

    listed = client.get(SNAPSHOTS, params={"world_id": "owner-world"}, headers=headers["owner"])
    assert listed.status_code == 200
    assert listed.json() == []


@pytest.mark.parametrize(("payload", "status", "seed"), [
    ({}, 200, None),
    ({"seed_mode": "alternate", "seed": 42}, 200, 42),
    ({"seed_mode": "replay", "seed": 42}, 422, None),
    ({"seed_mode": "alternate", "seed": -1}, 422, None),
    ({"seed_mode": "alternate", "seed": 2**53}, 422, None),
    ({"seed_mode": "sideways"}, 422, None),
], ids=["replay-default", "alternate-seed", "seed-needs-alternate", "negative", "too-big", "unknown-mode"])
def test_branch_seed_choice(snapshot_client, payload, status, seed):
    client, headers = snapshot_client
    snapshot_id = _create_snapshot(client, headers["owner"], "owner-world")
    response = client.post(
        f"{SNAPSHOTS}/restore", json={"snapshot_id": snapshot_id, **payload}, headers=headers["owner"],
    )
    assert response.status_code == status, response.text
    if status == 200:
        body = response.json()
        assert body["seed"] == seed
        assert body["seed_mode"] == payload.get("seed_mode", "replay")
        world = client.get(f"/game/worlds/{body['world_id']}", headers=headers["owner"]).json()
        assert world["world_config"].get("seed") == seed


def test_alternate_branch_without_a_seed_gets_a_new_one(snapshot_client):
    client, headers = snapshot_client
    snapshot_id = _create_snapshot(client, headers["owner"], "owner-world")
    response = client.post(
        f"{SNAPSHOTS}/restore",
        json={"snapshot_id": snapshot_id, "seed_mode": "alternate"},
        headers=headers["owner"],
    )
    assert response.status_code == 200, response.text
    assert isinstance(response.json()["seed"], int)
