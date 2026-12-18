"""Contract and manager bond behavior when wrestlers sign."""

from tests.conftest import make_test_async_engine
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service.player_action_handler import PlayerActionHandler
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, WorldDB, GameFederationDB, GameWrestlerDB, PlayerDB,
    PlayerActionDB, ContractDB, GameNarrativeLogDB, ManagerClientDB, ManagerDB, TalentOfferDB,
)


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as session:
        session.add_all([
            WorldDB(id="world", name="Signing", current_game_date="2026-01-04"),
            GameFederationDB(id="fed", world_id="world", name="Fed", is_npc=False),
            GameWrestlerDB(id="wrestler", world_id="world", name="Free Agent"),
            PlayerDB(id="player", user_id="user", world_id="world",
                     player_type="promoter", federation_id="fed"),
        ])
        await session.commit()
        yield session
    await engine.dispose()


@pytest.fixture
def signing_api(db, monkeypatch):
    async def _override_get_db():
        async with async_sessionmaker(bind=db.bind, autoflush=False, expire_on_commit=False)() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="user"))
    return TestClient(app, base_url="http://localhost", raise_server_exceptions=False)


@pytest.mark.parametrize("salary", [-100000, "-100000", float("inf"), float("nan"), "NaN"])
async def test_submit_signing_rejects_invalid_salary(db, signing_api, salary):
    response = signing_api.post(
        "/game/worlds/world/actions",
        content=json.dumps({
            "action_type": "sign_wrestler",
            "action_data": {"wrestler_id": "wrestler", "federation_id": "fed", "salary_weekly": salary},
        }),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 400, response.text
    assert "salary_weekly" in response.json()["message"]
    assert (await db.scalar(select(func.count()).select_from(PlayerActionDB)) or 0) == 0


async def test_submit_and_process_signing_allows_zero_salary(db, signing_api):
    response = signing_api.post("/game/worlds/world/actions", json={
        "action_type": "sign_wrestler",
        "action_data": {"wrestler_id": "wrestler", "federation_id": "fed", "salary_weekly": 0},
    })

    assert response.status_code == 202, response.text
    await WorldTicker(db, "world")._process_player_actions()
    assert (await db.scalars(select(ContractDB))).one().salary_weekly == 0


async def test_signing_narrative_names_destination_federation(db, signing_api):
    federation = await db.get(GameFederationDB, "fed")
    federation.name = "Pacific Coast Wrestling"
    federation.short_name = "PCW"
    await db.commit()

    response = signing_api.post("/game/worlds/world/actions", json={
        "action_type": "sign_wrestler",
        "action_data": {"wrestler_id": "wrestler", "federation_id": "fed"},
    })
    assert response.status_code == 202, response.text
    await WorldTicker(db, "world")._process_player_actions()
    await db.commit()

    response = signing_api.get("/game/worlds/world/narrative")
    assert response.status_code == 200, response.text
    assert [entry["description"] for entry in response.json() if entry["event_type"] == "signing"] == [
        "Free Agent signed with Pacific Coast Wrestling",
    ]


@pytest.mark.parametrize("salary", [-100000, float("inf"), float("nan")])
async def test_pending_signing_with_invalid_salary_creates_no_contract(db, salary):
    action = PlayerActionDB(
        world_id="world", player_id="player", action_type="sign_wrestler",
        action_data={"wrestler_id": "wrestler", "federation_id": "fed", "salary_weekly": salary},
    )
    db.add(action)
    await db.commit()

    await WorldTicker(db, "world")._process_player_actions()
    await db.commit()

    assert action.status == "failed"
    assert "salary_weekly" in action.result["error"]
    assert (await db.scalar(select(func.count()).select_from(ContractDB)) or 0) == 0


@pytest.mark.parametrize("federation_id", ["fed", "other-fed"])
async def test_duplicate_queued_signings_only_create_one_contract(db, federation_id):
    db.add(GameFederationDB(id="other-fed", world_id="world", name="Other Fed", is_npc=False))
    actions = [PlayerActionDB(
        world_id="world", player_id="player", action_type="sign_wrestler",
        action_data={"wrestler_id": "wrestler", "federation_id": fed, "salary_weekly": 1000},
    ) for fed in ["fed", federation_id]]
    db.add_all(actions)
    await db.commit()

    ticker = WorldTicker(db, "world")
    await ticker._process_player_actions()
    await db.commit()

    assert sorted(a.status for a in actions) == ["completed", "failed"]
    completed = next(a for a in actions if a.status == "completed")
    failed = next(a for a in actions if a.status == "failed")
    assert failed.result == {"error": "Wrestler already under contract"}
    contracts = list((await db.scalars(select(ContractDB).filter_by(status="active"))).all())
    assert len(contracts) == 1
    assert completed.result["contract_id"] == contracts[0].id
    assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(event_type="signing")) or 0) == 1
    assert sum(c.salary_weekly for c in contracts) == 1000
    with patch("game_service.world_ticker.random.uniform", return_value=5000):
        await ticker._economy_tick()
    assert sum(f.weekly_expenses for f in list((await db.scalars(select(GameFederationDB))).all())) == 11000


async def test_signing_returns_persisted_contract_without_committing(db):
    world = await db.get(WorldDB, "world")
    handler = PlayerActionHandler(db, world, lambda *args: None)
    result = await handler.execute(PlayerActionDB(
        action_type="sign_wrestler",
        action_data={"wrestler_id": "wrestler", "federation_id": "fed"},
    ))
    assert result["contract_id"] is not None
    contract = (await db.scalars(select(ContractDB))).one()
    assert result == {"contract_id": contract.id, "wrestler": "Free Agent"}
    assert contract.salary_weekly == 1000
    await db.rollback()
    assert (await db.scalar(select(func.count()).select_from(ContractDB)) or 0) == 0


async def test_signing_missing_wrestler_does_not_create_contract(db):
    handler = PlayerActionHandler(db, await db.get(WorldDB, "world"), lambda *args: None)
    with pytest.raises(ValueError, match="Wrestler not found"):
        await handler.execute(PlayerActionDB(action_type="sign_wrestler", action_data={}))
    await db.commit()
    assert (await db.scalar(select(func.count()).select_from(ContractDB)) or 0) == 0


@pytest.mark.parametrize("via_talent_offer", [False, True], ids=["promoter-signing", "talent-offer"])
async def test_signing_ends_only_rival_manager_bonds(db, signing_api, via_talent_offer):
    db.add(GameFederationDB(id="rival", world_id="world", name="Rival Fed", is_npc=False))
    await db.flush()
    for label, federation in [("rival", "rival"), ("home", "fed"), ("independent", None)]:
        db.add(ManagerDB(id=f"{label}-manager", world_id="world", name=f"{label.title()} Manager",
                         federation_id=federation))
        await db.flush()
        db.add(ManagerClientDB(id=f"{label}-bond", world_id="world", manager_id=f"{label}-manager",
                               client_wrestler_id="wrestler"))

    if via_talent_offer:
        (await db.get(WorldDB, "world")).current_game_date = "2026-01-03"
        (await db.get(GameWrestlerDB, "wrestler")).is_npc = True
        db.add_all([
            ContractDB(world_id="world", wrestler_id="wrestler", federation_id="rival",
                       start_date="2026-01-01"),
            TalentOfferDB(world_id="world", wrestler_id="wrestler", federation_id="fed",
                          offered_date="2026-01-03", salary_offered=2500),
        ])
    await db.commit()

    if not via_talent_offer:
        response = signing_api.post("/game/worlds/world/actions", json={
            "action_type": "sign_wrestler",
            "action_data": {"wrestler_id": "wrestler", "federation_id": "fed"},
        })
        assert response.status_code == 202, response.text
    with patch("game_service.inter_federation_service.random") as rng:
        rng.random.return_value = 0.0
        tick = signing_api.post("/game/worlds/world/tick")
    assert tick.status_code == 200, tick.text
    signing_date = tick.json()["current_game_date"]
    assert (await db.scalars(select(ContractDB).filter_by(status="active"))).one().federation_id == "fed"
    if via_talent_offer:
        assert (await db.scalars(select(TalentOfferDB))).one().status == "accepted"

    bonds = signing_api.get("/game/worlds/world/manager-bonds")
    assert bonds.status_code == 200, bonds.text
    assert {bond["id"] for bond in bonds.json()} == {"home-bond", "independent-bond"}
    rival_bond = await db.get(ManagerClientDB, "rival-bond")
    assert rival_bond.is_active is False
    assert rival_bond.contract_ended == signing_date
    event = (await db.scalars(select(GameNarrativeLogDB).filter_by(event_type="manager_removed"))).one()
    assert event.game_date == signing_date
    assert event.description == "Rival Manager has parted ways with Free Agent!"
