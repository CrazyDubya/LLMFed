"""Queued actions must not escape their world or their player's control."""

from tests.conftest import make_test_async_engine
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service.player_action_handler import PlayerActionHandler
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, WorldDB, PlayerDB, PlayerActionDB, GameFederationDB, GameWrestlerDB,
    WrestlerStatsDB, ContractDB, StableDB, ManagerDB, ManagerClientDB, StorylineDB,
    StorylineParticipantDB,
)


@pytest.fixture
async def action_db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as db:
        for world in ("a", "b"):
            db.add_all([
                WorldDB(id=world, name=world),
                GameFederationDB(id=f"fed-{world}", world_id=world, name=world),
                GameWrestlerDB(id=f"w-{world}", world_id=world, name=world),
                WrestlerStatsDB(wrestler_id=f"w-{world}", power=57),
                StableDB(id=f"stable-{world}", world_id=world, federation_id=f"fed-{world}", name=world),
                ManagerDB(id=f"manager-{world}", world_id=world, name=world),
                ManagerClientDB(id=f"bond-{world}", world_id=world,
                                manager_id=f"manager-{world}", client_wrestler_id=f"w-{world}"),
                StorylineDB(id=f"story-{world}", world_id=world, federation_id=f"fed-{world}", name=world),
            ])
        db.add(GameWrestlerDB(id="w-b2", world_id="b", name="Second wrestler"))
        db.add(PlayerDB(id="player", user_id="user", world_id="b", player_type="promoter", federation_id="fed-b"))
        await db.commit()
        yield db
    await engine.dispose()


CASES = [
    ("train", {"wrestler_id": "w-a", "stat": "power"}),
    ("sign_wrestler", {"wrestler_id": "w-a", "federation_id": "fed-b"}),
    ("sign_wrestler", {"wrestler_id": "w-b", "federation_id": "fed-a"}),
    ("book_show", {"federation_id": "fed-a"}),
    ("cut_promo", {"wrestler_id": "w-a"}),
    ("cut_promo", {"wrestler_id": "w-b", "target_wrestler_id": "w-a"}),
    ("request_match", {"wrestler_id": "w-a"}),
    ("open_challenge", {"wrestler_id": "w-a"}),
    ("form_stable", {"leader_id": "w-a", "founding_member_ids": ["w-b"]}),
    ("form_stable", {"leader_id": "w-b", "founding_member_ids": ["w-a"]}),
    ("form_stable", {"leader_id": "w-b", "manager_id": "manager-a"}),
    ("join_stable", {"stable_id": "stable-a", "wrestler_id": "w-b"}),
    ("join_stable", {"stable_id": "stable-b", "wrestler_id": "w-a"}),
    ("leave_stable", {"stable_id": "stable-a", "wrestler_id": "w-b"}),
    ("dissolve_stable", {"stable_id": "stable-a"}),
    ("assign_manager", {"manager_id": "manager-a", "client_wrestler_id": "w-b"}),
    ("assign_manager", {"manager_id": "manager-b", "client_wrestler_id": "w-a"}),
    ("create_manager", {"name": "New", "federation_id": "fed-a"}),
    ("remove_manager", {"bond_id": "bond-a"}),
    ("create_storyline", {"wrestler_ids": ["w-b", "w-a"]}),
    ("create_storyline", {"wrestler_ids": ["w-b", "w-b2"], "federation_id": "fed-a"}),
    ("advance_storyline", {"storyline_id": "story-a", "heat_boost": 10}),
]


@pytest.mark.parametrize("kind,data", CASES)
async def test_handler_rejects_foreign_targets(action_db, kind, data):
    if kind in ("train", "cut_promo", "request_match", "open_challenge"):
        (await action_db.get(PlayerDB, "player")).player_type = "wrestler"
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a, **kw: None)
    with pytest.raises(ValueError, match="not found in this world"):
        await handler.execute(PlayerActionDB(world_id="b", player_id="player", action_type=kind, action_data=data))
    assert (await action_db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id="w-a"))).one().power == 57
    assert (await action_db.scalar(select(func.count()).select_from(ContractDB)) or 0) == 0


def _override_db_for(session):
    sessions = async_sessionmaker(bind=session.bind, expire_on_commit=False)

    async def _override():
        async with sessions() as s:
            yield s

    return _override


@pytest.mark.parametrize("target", ["w-a", "missing"])
async def test_http_rejects_foreign_or_missing_train(action_db, monkeypatch, target):
    (await action_db.get(PlayerDB, "player")).player_type = "wrestler"
    await action_db.commit()
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_db_for(action_db))
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="user"))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/game/worlds/b/actions", json={
            "action_type": "train", "action_data": {"wrestler_id": target, "stat": "power"},
        })
    assert response.status_code == 400, response.text
    assert "not found in this world" in response.json()["message"]
    assert (await action_db.scalar(select(func.count()).select_from(PlayerActionDB)) or 0) == 0


async def test_http_get_action_beyond_first_page_is_scoped_to_own_player_and_world(action_db, monkeypatch):
    now = datetime.now(timezone.utc)
    action_db.add_all([
        PlayerDB(id="other-b", user_id="other", world_id="b", player_type="promoter"),
        PlayerDB(id="own-a", user_id="user", world_id="a", player_type="promoter"),
    ])
    action_db.add_all([
        PlayerActionDB(id="tracked", world_id="b", player_id="player", action_type="train",
                       action_data={}, status="completed", submitted_at=now - timedelta(days=1)),
        PlayerActionDB(id="foreign", world_id="b", player_id="other-b", action_type="train", action_data={}),
        PlayerActionDB(id="wrong-world", world_id="a", player_id="player", action_type="train", action_data={}),
        *(PlayerActionDB(world_id="b", player_id="player", action_type="train",
                         action_data={}, submitted_at=now) for _ in range(50)),
    ])
    await action_db.commit()

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_db_for(action_db))
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="user"))
    with TestClient(app, base_url="http://localhost") as client:
        actions = client.get("/game/worlds/b/actions").json()
        assert len(actions) == 50
        assert all(row["id"] != "tracked" for row in actions)
        response = client.get("/game/worlds/b/actions/tracked")
        assert response.status_code == 200, response.text
        assert (response.json()["id"], response.json()["status"]) == ("tracked", "completed")
        for path in ("a/actions/tracked", "b/actions/wrong-world", "b/actions/foreign", "b/actions/missing"):
            assert client.get(f"/game/worlds/{path}").status_code == 404


async def test_train_only_owned_wrestler(action_db):
    player = await action_db.get(PlayerDB, "player")
    player.player_type = "wrestler"
    player.wrestler_id = "other"
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    with pytest.raises(ValueError, match="control"):
        await handler.execute(PlayerActionDB(world_id="b", player_id=player.id, action_type="train",
                                       action_data={"wrestler_id": "w-b", "stat": "power"}))


async def test_train_owned_wrestler(action_db):
    player = await action_db.get(PlayerDB, "player")
    player.player_type = "wrestler"
    player.wrestler_id = "w-b"
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    result = await handler.execute(PlayerActionDB(world_id="b", player_id=player.id, action_type="train",
                                           action_data={"wrestler_id": "w-b", "stat": "power"}))
    assert result["new"] > 57


async def test_empty_train_rejected(action_db):
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    with pytest.raises(ValueError):
        await handler.execute(PlayerActionDB(world_id="b", player_id="player", action_type="train", action_data={}))


@pytest.mark.parametrize("kind,data", CASES[:2])
async def test_legacy_queued_actions_fail_without_mutation(action_db, kind, data):
    if kind == "train":
        (await action_db.get(PlayerDB, "player")).player_type = "wrestler"
    action = PlayerActionDB(world_id="b", player_id="player", action_type=kind, action_data=data)
    action_db.add(action)
    await action_db.commit()
    await WorldTicker(action_db, "b")._process_player_actions()
    await action_db.commit()
    assert action.status == "failed"
    assert "not found in this world" in action.result["error"]
    assert (await action_db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id="w-a"))).one().power == 57
    assert (await action_db.scalar(select(func.count()).select_from(ContractDB)) or 0) == 0


@pytest.mark.parametrize("kind,data", [
    ("book_show", {"federation_id": "fed-b"}),
    ("dissolve_stable", {"stable_id": "stable-b"}),
    ("advance_storyline", {"storyline_id": "story-b", "heat_boost": 20}),
    ("remove_manager", {"bond_id": "bond-b"}),
])
async def test_promoter_cannot_manage_another_federation(action_db, kind, data):
    (await action_db.get(ManagerDB, "manager-b")).federation_id = "fed-b"
    (await action_db.get(PlayerDB, "player")).federation_id = "other-fed"
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    with pytest.raises(ValueError, match="control this federation"):
        await handler.execute(PlayerActionDB(world_id="b", player_id="player", action_type=kind, action_data=data))


async def test_http_allows_valid_signing(action_db, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_db_for(action_db))
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="user"))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/game/worlds/b/actions", json={
            "action_type": "sign_wrestler", "action_data": {"wrestler_id": "w-b", "federation_id": "fed-b"},
        })
    assert response.status_code == 202, response.text
    await WorldTicker(action_db, "b")._process_player_actions()
    assert (await action_db.scalars(select(PlayerActionDB))).one().status == "completed"
    assert (await action_db.scalars(select(ContractDB))).one().world_id == "b"


async def test_action_world_must_match_handler(action_db):
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    with pytest.raises(ValueError, match="Action not found in this world"):
        await handler.execute(PlayerActionDB(world_id="a", player_id="player", action_type="train", action_data={}))


@pytest.mark.parametrize("local_storyline", [False, True])
async def test_promo_only_heats_storyline_in_action_world(action_db, local_storyline):
    player = await action_db.get(PlayerDB, "player")
    player.player_type = "wrestler"
    player.wrestler_id = "w-b"
    action_db.add(GameWrestlerDB(id="rival", world_id="b", name="Rival"))
    foreign = await action_db.get(StorylineDB, "story-a")
    local = await action_db.get(StorylineDB, "story-b")
    foreign.heat = local.heat = 30
    for story in ([foreign, local] if local_storyline else [foreign]):
        for wrestler_id in ("w-b", "rival"):
            action_db.add(StorylineParticipantDB(storyline_id=story.id, wrestler_id=wrestler_id))
    await action_db.commit()
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a, **kw: None)
    result = await handler.execute(PlayerActionDB(
        world_id="b", player_id="player", action_type="cut_promo",
        action_data={"wrestler_id": "w-b", "target_wrestler_id": "rival"},
    ))
    assert foreign.heat == 30
    if local_storyline:
        assert local.heat == 30 + result["storyline_heat_boost"]
    else:
        assert "storyline_heat_boost" not in result


@pytest.mark.parametrize("field,kind", [("wrestler_ids", "create_storyline"), ("founding_member_ids", "form_stable")])
@pytest.mark.parametrize("ids", [[], ["w-b"] * 100, ["w-b", "missing"], ["w-b", "w-a"]])
async def test_list_validation_uses_single_scoped_query(action_db, field, kind, ids):
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT") and "FROM game_wrestlers" in statement:
            statements.append((statement, parameters))

    event.listen(action_db.bind._proxied, "before_cursor_execute", record)
    try:
        action = PlayerActionDB(world_id="b", player_id="player", action_type=kind, action_data={field: ids})
        if field == "wrestler_ids" and len(set(ids)) != len(ids):
            with pytest.raises(ValueError, match="Storyline wrestler IDs must be unique"):
                await handler.validate(action)
            assert statements == []
            return
        if "missing" in ids or "w-a" in ids:
            with pytest.raises(ValueError, match="Wrestler not found in this world"):
                await handler.validate(action)
        else:
            await handler.validate(action)
    finally:
        event.remove(action_db.bind._proxied, "before_cursor_execute", record)
    assert len(statements) == (1 if ids else 0)
    if ids:
        assert "world_id =" in statements[0][0]
        assert statements[0][1].count("w-b") == 1


async def test_invalid_role_rejected_before_loading_targets(action_db):
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(action_db.bind._proxied, "before_cursor_execute", record)
    try:
        with pytest.raises(ValueError, match="control this wrestler"):
            await handler.validate(PlayerActionDB(world_id="b", player_id="player", action_type="train",
                                            action_data={"wrestler_id": "w-b"}))
    finally:
        event.remove(action_db.bind._proxied, "before_cursor_execute", record)
    assert not any("FROM game_wrestlers" in statement for statement in statements)


@pytest.mark.parametrize("entrypoint", ["validate", "execute", "_action_sign_wrestler"])
async def test_legacy_foreign_contract_blocks_duplicate_signing(action_db, entrypoint):
    action_db.add(ContractDB(world_id="a", wrestler_id="w-b", federation_id="fed-a",
                             start_date="2026-01-01", status="active", salary_weekly=1000))
    await action_db.commit()
    handler = PlayerActionHandler(action_db, await action_db.get(WorldDB, "b"), lambda *a: None)
    action = PlayerActionDB(world_id="b", player_id="player", action_type="sign_wrestler",
                            action_data={"wrestler_id": "w-b", "federation_id": "fed-b"})
    with pytest.raises(ValueError, match="Wrestler already under contract"):
        await getattr(handler, entrypoint)(action.action_data if entrypoint == "_action_sign_wrestler" else action)
    assert (await action_db.scalar(select(func.count()).select_from(ContractDB)) or 0) == 1
    assert (await action_db.scalars(select(ContractDB))).one().world_id == "a"
