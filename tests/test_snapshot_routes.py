from sqlalchemy.pool import NullPool
"""HTTP tests for world access on snapshot and manual tick routes."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service.world_ticker import WorldTicker
from models.db_models import Base
from models.game_models import ContractDB, ContractRenewalDB, GameFederationDB, GameWrestlerDB, PlayerDB, UserDB, WorldDB


SNAPSHOTS = "/game/snapshots"


@pytest.fixture
async def snapshot_sessions(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'snapshots.db'}", poolclass=NullPool)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    await engine.dispose()


@pytest_asyncio.fixture
async def snapshot_client(tmp_path, monkeypatch, snapshot_sessions):
    db_path = tmp_path / "snapshots.db"
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with snapshot_sessions.begin() as db:
        headers = {}
        for username in ("owner", "other"):
            user = UserDB(id=username, username=username, email=f"{username}@example.test", password_hash="unused")
            world = WorldDB(id=f"{username}-world", name=f"{username}'s world")
            db.add_all([user, world])
            await db.flush()
            db.add(PlayerDB(user_id=user.id, world_id=world.id, player_type="promoter"))
            headers[username] = {"Authorization": f"Bearer {create_access_token({'sub': user.id})}"}

    async def override_db_sync():
        async with snapshot_sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
        yield client, headers
    await auth_engine.dispose()


def _create_snapshot(client, headers, world_id):
    response = client.post(SNAPSHOTS, json={"world_id": world_id}, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["snapshot_id"]


@pytest.fixture
async def branch_choices(snapshot_sessions, snapshot_client):
    async with snapshot_sessions.begin() as db:
        db.add_all([
            GameFederationDB(id="owner-fed", world_id="owner-world", name="Owner Fed", is_npc=False),
            GameFederationDB(id="rival-fed", world_id="owner-world", name="Rival Fed"),
            GameWrestlerDB(id="rival-wrestler", world_id="owner-world", name="Rival Wrestler"),
            GameWrestlerDB(id="retired-wrestler", world_id="owner-world", name="Retired Wrestler",
                           is_active=False, retirement_date="2026-01-01"),
            GameFederationDB(id="foreign-fed", world_id="other-world", name="Foreign Fed"),
        ])
        await db.flush()
        (await db.scalars(select(PlayerDB).filter_by(user_id="owner", world_id="owner-world"))).one().federation_id = "owner-fed"
    client, users = snapshot_client
    headers = users["owner"]
    return client, headers, _create_snapshot(client, headers, "owner-world")


@pytest.mark.parametrize("role, name", [
    ({"mode": "existing", "player_type": "promoter", "entity_id": "rival-fed"}, "Rival Fed"),
    ({"mode": "existing", "player_type": "wrestler", "entity_id": "rival-wrestler"}, "Rival Wrestler"),
    ({"mode": "new", "player_type": "promoter", "federation_name": "New Fed"}, "New Fed"),
    ({"mode": "new", "player_type": "wrestler"}, "The Rookie"),
], ids=["existing-promoter", "existing-wrestler", "new-promoter", "new-wrestler"])
async def test_branch_honors_selected_role(branch_choices, snapshot_sessions, role, name):
    client, headers, snapshot_id = branch_choices
    restore = client.post(f"{SNAPSHOTS}/restore", headers=headers, json={"snapshot_id": snapshot_id, "role": role})
    assert restore.status_code == 200, restore.text
    branch_id = restore.json()["world_id"]
    player = restore.json()["player"]
    assert player["player_type"] == role["player_type"]
    assert player["world_id"] == branch_id
    promoter = role["player_type"] == "promoter"
    model, link = (GameFederationDB, "federation_id") if promoter else (GameWrestlerDB, "wrestler_id")
    async with snapshot_sessions() as db:
        entity = (await db.scalars(select(model).filter_by(world_id=branch_id, id=player[link]))).one()
        assert entity.name == name
        assert entity.id != role.get("entity_id")
        assert not entity.is_npc
        if not promoter:
            assert entity.personality_traits["player_controlled"] is True
        assert (await db.scalars(select(GameFederationDB).filter_by(world_id=branch_id, name="Owner Fed"))).one().is_npc
        assert not (await db.get(GameFederationDB, "owner-fed")).is_npc
        assert (await db.scalar(select(func.count()).select_from(PlayerDB).filter_by(world_id=branch_id)) or 0) == 1
    tick = client.post(f"/game/worlds/{branch_id}/tick", headers=headers)
    assert tick.status_code == 200, tick.text


@pytest.mark.parametrize("role, status", [
    ({"mode": "unknown"}, 422),
    ({"mode": "existing", "player_type": "promoter"}, 422),
    ({"mode": "new", "player_type": "viewer"}, 422),
    ({"mode": "existing", "player_type": "promoter", "entity_id": "foreign-fed"}, 400),
    ({"mode": "existing", "player_type": "promoter", "entity_id": "rival-wrestler"}, 400),
    pytest.param({"mode": "existing", "player_type": "wrestler", "entity_id": "retired-wrestler"}, 400,
                 id="retired-wrestler"),
])
async def test_invalid_branch_choice_leaves_no_branch(branch_choices, snapshot_sessions, role, status):
    client, headers, snapshot_id = branch_choices
    restore = client.post(f"{SNAPSHOTS}/restore", headers=headers, json={"snapshot_id": snapshot_id, "role": role})
    assert restore.status_code == status, restore.text
    if status == 400:
        assert restore.json()["message"] == "Selected role is not available in the snapshot"
    async with snapshot_sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(WorldDB)) or 0) == 2
        assert (await db.scalar(select(func.count()).select_from(PlayerDB)) or 0) == 2


async def test_branch_wrestler_gets_an_offer_for_an_open_ai_renewal(branch_choices, snapshot_sessions):
    client, headers, _ = branch_choices
    async with snapshot_sessions.begin() as db:
        (await db.get(GameWrestlerDB, "rival-wrestler")).popularity = 70
        contract = ContractDB(
            id="rival-contract", world_id="owner-world", wrestler_id="rival-wrestler",
            federation_id="rival-fed", start_date="2025-01-01", end_date="2026-01-07", salary_weekly=3000,
        )
        db.add(contract)
        await db.flush()
        db.add(ContractRenewalDB(
            world_id="owner-world", contract_id=contract.id, wrestler_id="rival-wrestler", federation_id="rival-fed",
            current_salary=3000, ask_salary=3000, deadline=contract.end_date, opened_date="2026-01-01",
        ))
    snapshot_id = _create_snapshot(client, headers, "owner-world")
    restore = client.post(f"{SNAPSHOTS}/restore", headers=headers, json={
        "snapshot_id": snapshot_id, "role": {"mode": "existing", "player_type": "wrestler",
                                             "entity_id": "rival-wrestler"},
    })
    assert restore.status_code == 200, restore.text
    branch_id = restore.json()["world_id"]
    assert client.post(f"/game/worlds/{branch_id}/tick", headers=headers).status_code == 200
    async with snapshot_sessions() as db:
        renewal = (await db.scalars(select(ContractRenewalDB).filter_by(world_id=branch_id))).one()
        assert renewal.status == "offered"
        assert renewal.offer_salary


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


async def test_named_checkpoint_survives_restart_and_opens_playable_branch(tmp_path, monkeypatch):
    from models.game_models import GameFederationDB

    db_path = tmp_path / "restart.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        user = UserDB(id="u1", username="owner", email="owner@example.test", password_hash="unused")
        world = WorldDB(id="w1", name="Main Timeline")
        fed = GameFederationDB(id="f1", world_id="w1", name="Apex Wrestling", short_name="AW", is_npc=False)
        db.add_all([user, world, fed])
        await db.flush()
        db.add(PlayerDB(user_id="u1", world_id="w1", player_type="promoter", federation_id="f1"))
        headers = {"Authorization": f"Bearer {create_access_token({'sub': 'u1'})}"}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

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
        await auth_engine.dispose()
        await engine.dispose()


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
