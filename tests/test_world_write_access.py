from sqlalchemy.pool import NullPool
"""World write authorization regressions against the real game routes."""

from unittest.mock import Mock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import inter_federation_service
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB,
    ManagerClientDB, ManagerDB, PlayerDB, StorylineDB,
    TalentOfferDB, UserDB, WorldDB,
)


async def seed_worlds(sessions):
    async with sessions.begin() as db:
        db.add_all([
            WorldDB(id="home", name="Home", current_game_date="2026-01-12"),
            WorldDB(id="away", name="Away", current_game_date="2026-01-10"),
            *[
                UserDB(id=name, username=name, email=f"{name}@example.test", password_hash="unused", role=role)
                for name, role in [("member", "player"), ("outsider", "player"), ("admin", "admin")]
            ],
        ])
        await db.flush()
        db.add_all([
            GameWrestlerDB(id="hero", world_id="home", name="Hero"),
            GameWrestlerDB(id="rival", world_id="home", name="Rival"),
            GameWrestlerDB(id="away-wrestler", world_id="away", name="Away Wrestler"),
            GameFederationDB(id="away-fed", world_id="away", name="Away Federation"),
            GameFederationDB(id="home-fed", world_id="home", name="Home Federation", is_npc=False),
            GameFederationDB(id="rival-fed", world_id="home", name="Rival Federation"),
            ManagerDB(id="freelance", world_id="home", name="Freelancer"),
            StorylineDB(id="story", world_id="home", name="Rivalry"),
        ])
        await db.flush()
        db.add_all([
            PlayerDB(user_id="member", world_id="home", player_type="wrestler", wrestler_id="hero"),
            PlayerDB(user_id="outsider", world_id="away", player_type="promoter", federation_id="away-fed"),
            UserDB(id="promoter", username="promoter", email="promoter@example.test", password_hash="unused"),
            PlayerDB(user_id="promoter", world_id="home", player_type="promoter", federation_id="home-fed"),
            ContractDB(world_id="home", wrestler_id="rival", federation_id="rival-fed", start_date="2026-01-01",
                       end_date="2026-01-14", salary_weekly=2000),
            ManagerClientDB(id="bond", world_id="home", manager_id="freelance", client_wrestler_id="rival"),
        ])


@pytest_asyncio.fixture
async def world_client(tmp_path, monkeypatch):
    path = tmp_path / "world-write.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{path}", poolclass=NullPool)
    sessions = async_sessionmaker(engine, autoflush=False, expire_on_commit=False)
    auth_sessions = async_sessionmaker(auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    await seed_worlds(sessions)

    async def sync_db():
        async with sessions() as db:
            yield db

    async def async_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, sync_db)
    monkeypatch.setitem(app.dependency_overrides, get_db, async_db)
    client = TestClient(app, base_url="http://localhost")
    try:
        yield client
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


WRITE_CASES = [
    ("POST", "/game/worlds/home/promos", {"wrestler_id": "hero", "player_content": "See you in the ring."}, 201),
    ("POST", "/game/worlds/home/managers", {"name": "New Manager"}, 201),
    ("POST", "/game/worlds/home/manager-bonds", {"manager_id": "freelance", "client_wrestler_id": "hero"}, 201),
    ("DELETE", "/game/manager-bonds/bond", None, 204),
    ("POST", "/game/worlds/home/storylines", {"name": "New Rivalry", "wrestler_ids": ["hero", "rival"]}, 201),
    ("PATCH", "/game/storylines/story", {"status": "climax"}, 200),
]


@pytest.mark.parametrize(("method", "path", "payload", "success"), WRITE_CASES)
@pytest.mark.parametrize("user", ["outsider", "member", "admin"])
def test_world_write_access(world_client, method, path, payload, success, user):
    token = create_access_token({"sub": user})
    response = world_client.request(method, path, json=payload, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == (403 if user == "outsider" else success), response.text


@pytest.mark.parametrize("resource", ["managers", "manager-bonds", "storylines"])
def test_outsider_can_read_world(world_client, resource):
    token = create_access_token({"sub": "outsider"})
    response = world_client.get(f"/game/worlds/home/{resource}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text


def test_manager_bond_requires_manager_in_world(world_client):
    token = create_access_token({"sub": "outsider"})
    response = world_client.post(
        "/game/worlds/away/manager-bonds",
        json={"manager_id": "freelance", "client_wrestler_id": "away-wrestler"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404, response.text


def test_promo_requires_wrestler_in_world(world_client):
    token = create_access_token({"sub": "member"})
    response = world_client.post(
        "/game/worlds/home/promos",
        json={"wrestler_id": "away-wrestler", "player_content": "See you in the ring."},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404, response.text


@pytest.mark.parametrize(("path", "payload"), [
    ("/game/worlds/home/managers?federation_id=away-fed", {"name": "New Manager"}),
    ("/game/worlds/home/storylines", {"federation_id": "away-fed", "wrestler_ids": ["hero", "rival"]}),
])
def test_other_world_federation_does_not_grant_write_access(world_client, path, payload):
    token = create_access_token({"sub": "outsider"})
    response = world_client.post(path, json=payload, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403, response.text


@pytest.mark.parametrize(("kind", "old_status", "buyer_budget", "seller_budget"), [
    ("expiring", "expired", 100000, 100000),
    ("buyout", "terminated", 92000, 108000),
])
async def test_promoter_talent_offers(world_client, kind, old_status, buyer_budget, seller_budget):
    path = "/game/worlds/home/federations/home-fed/talent-offers"
    owner = {"Authorization": f"Bearer {create_access_token({'sub': 'promoter'})}"}
    outsider = {"Authorization": f"Bearer {create_access_token({'sub': 'outsider'})}"}
    payload = {"wrestler_id": "rival", "kind": kind, "salary_offered": 3000}
    response = world_client.get(path, headers=owner)
    assert response.status_code == 200, response.text
    assert response.json()["targets"][0]["wrestler_name"] == "Rival"
    assert world_client.post(path, headers=outsider, json=payload).status_code == 403
    assert world_client.post(path, headers=owner, json={**payload, "wrestler_id": "away-wrestler"}).status_code == 400
    response = world_client.post(path, headers=owner, json=payload)
    assert response.status_code == 201, response.text
    assert response.json()["status"] == "pending"
    assert response.json()["expires_date"] == "2026-01-27"
    assert world_client.post(path, headers=owner, json=payload).status_code == 400
    response = world_client.post("/game/worlds/home/tick?days=1", headers=owner)
    assert response.status_code == 200, response.text
    offers = world_client.get(path, headers=owner).json()["offers"]
    if kind == "expiring":
        assert offers[0]["status"] == "pending"
        response = world_client.post("/game/worlds/home/tick?days=1", headers=owner)
        assert response.status_code == 200, response.text
        offers = world_client.get(path, headers=owner).json()["offers"]
    assert offers[0]["status"] == "accepted"
    assert world_client.get("/game/federations/home-fed", headers=owner).json()["budget"] == buyer_budget
    assert world_client.get("/game/federations/rival-fed", headers=owner).json()["budget"] == seller_budget
    assert [w["id"] for w in world_client.get("/game/federations/home-fed/roster", headers=owner).json()] == ["rival"]
    assert world_client.get("/game/federations/rival-fed/roster", headers=owner).json() == []
    override = app.dependency_overrides[get_db]()
    try:
        db = await anext(override)
        assert (await db.scalars(select(ContractDB).filter_by(federation_id="rival-fed"))).one().status == old_status
        replacement = (await db.scalars(select(ContractDB).filter_by(federation_id="home-fed"))).one()
        assert replacement.salary_weekly == 3000
        assert replacement.end_date is not None
    finally:
        await override.aclose()


@pytest.mark.parametrize(("change", "status", "outcome"), [
    ("deadline", "expired", "The offer deadline passed."),
    ("player", "rejected", "The original contract or federation is no longer eligible."),
    ("budget", "rejected", "Your federation no longer has enough budget."),
    ("salary", "rejected", "The wrestler declined a lower weekly salary."),
])
async def test_unsuccessful_talent_offer_keeps_original_roster(world_client, change, status, outcome):
    path = "/game/worlds/home/federations/home-fed/talent-offers"
    owner = {"Authorization": f"Bearer {create_access_token({'sub': 'promoter'})}"}
    salary = 1000 if change == "salary" else 3000
    kind = "expiring" if change == "deadline" else "buyout"
    payload = {"wrestler_id": "rival", "kind": kind, "salary_offered": salary}
    response = world_client.post(path, headers=owner, json=payload)
    assert response.status_code == 201, response.text
    override = app.dependency_overrides[get_db]()
    try:
        db = await anext(override)
        if change == "deadline":
            (await db.get(WorldDB, "home")).current_game_date = "2026-01-26"
            (await db.scalars(select(ContractDB).filter_by(federation_id="rival-fed"))).one().end_date = "2026-03-01"
        elif change == "player":
            (await db.get(GameWrestlerDB, "rival")).is_npc = False
        elif change == "budget":
            (await db.get(GameFederationDB, "home-fed")).budget = 1000
        await db.commit()
    finally:
        await override.aclose()

    response = world_client.post("/game/worlds/home/tick?days=1", headers=owner)
    assert response.status_code == 200, response.text
    offer = world_client.get(path, headers=owner).json()["offers"][0]
    assert (offer["status"], offer["outcome"]) == (status, outcome)
    assert world_client.get("/game/federations/rival-fed", headers=owner).json()["budget"] == 100000
    assert world_client.get("/game/federations/home-fed", headers=owner).json()["budget"] == (
        1000 if change == "budget" else 100000
    )
    assert [w["id"] for w in world_client.get("/game/federations/rival-fed/roster", headers=owner).json()] == ["rival"]
    assert world_client.get("/game/federations/home-fed/roster", headers=owner).json() == []


async def test_overlapping_promoter_offer_processors_only_settle_a_buyout_once(world_client, monkeypatch):
    path = "/game/worlds/home/federations/home-fed/talent-offers"
    owner = {"Authorization": f"Bearer {create_access_token({'sub': 'promoter'})}"}
    response = world_client.post(path, headers=owner, json={
        "wrestler_id": "rival", "kind": "buyout", "salary_offered": 3000,
    })
    assert response.status_code == 201, response.text

    first_session = app.dependency_overrides[get_db]()
    second_session = app.dependency_overrides[get_db]()
    get_active_contract = inter_federation_service.get_active_contract
    first_events, second_events = [], []

    async def process(db, events):
        await inter_federation_service.process_promoter_offers(
            db, await db.get(WorldDB, "home"), events, lambda *args, **kwargs: None, "2026-01-13",
            lambda *args: None,
        )
        await db.commit()

    try:
        first, second = await anext(first_session), await anext(second_session)

        async def read_concurrently(db, *args):
            contract = await get_active_contract(db, *args)
            if db is first:
                # Let the second tick commit after the first has read the pending offer and contract.
                await process(second, second_events)
            return contract

        monkeypatch.setattr(inter_federation_service, "get_active_contract", read_concurrently)
        await process(first, first_events)
        assert [c.federation_id for c in await first.scalars(select(ContractDB).filter_by(status="active"))] == ["home-fed"]
        assert (first_events, second_events) == ([], ["Rival signs with Home Federation!"])
        assert (await first.get(GameFederationDB, "home-fed")).budget == 92000
        assert (await first.get(GameFederationDB, "rival-fed")).budget == 108000
    finally:
        await first_session.aclose()
        await second_session.aclose()


async def test_sunday_buyout_rejects_an_older_npc_offer_for_the_same_wrestler(world_client, monkeypatch):
    path = "/game/worlds/home/federations/home-fed/talent-offers"
    owner = {"Authorization": f"Bearer {create_access_token({'sub': 'promoter'})}"}
    override = app.dependency_overrides[get_db]()
    try:
        db = await anext(override)
        (await db.get(WorldDB, "home")).current_game_date = "2026-01-10"
        db.add(GameFederationDB(id="third-fed", name="Third Federation", world_id="home"))
        await db.flush()
        db.add(TalentOfferDB(
            id="npc-old", world_id="home", federation_id="third-fed", wrestler_id="rival",
            offered_date="2026-01-09", expires_date="2026-01-23", salary_offered=9000,
        ))
        await db.commit()
    finally:
        await override.aclose()
    monkeypatch.setattr(inter_federation_service, "random", Mock(random=Mock(return_value=0.0)))

    response = world_client.post(path, headers=owner, json={
        "wrestler_id": "rival", "kind": "buyout", "salary_offered": 3000,
    })
    assert response.status_code == 201, response.text
    tick = world_client.post("/game/worlds/home/tick?days=1", headers=owner)
    assert tick.status_code == 200, tick.text
    assert tick.json()["current_game_date"] == "2026-01-11"
    assert world_client.get(path, headers=owner).json()["offers"][0]["status"] == "accepted"
    assert [w["id"] for w in world_client.get("/game/federations/home-fed/roster", headers=owner).json()] == ["rival"]
    override = app.dependency_overrides[get_db]()
    try:
        assert (await (await anext(override)).get(TalentOfferDB, "npc-old")).status == "rejected"
    finally:
        await override.aclose()


@pytest.mark.parametrize("kind", ["buyout", "expiring"])
async def test_promoter_transfer_vacates_only_the_sellers_titles(world_client, kind):
    path = "/game/worlds/home/federations/home-fed/talent-offers"
    owner = {"Authorization": f"Bearer {create_access_token({'sub': 'promoter'})}"}
    override = app.dependency_overrides[get_db]()
    try:
        db = await anext(override)
        for federation_id in ("rival-fed", "home-fed"):
            db.add(ChampionshipDB(
                id=f"title-{federation_id}", world_id="home", federation_id=federation_id,
                name=f"{federation_id} Championship", current_holder_id="rival",
                current_reign_start="2026-01-01", defenses=3,
            ))
        await db.flush()
        for federation_id in ("rival-fed", "home-fed"):
            db.add(ChampionshipHistoryDB(
                championship_id=f"title-{federation_id}", wrestler_id="rival", reign_start="2026-01-01",
            ))
        await db.commit()
    finally:
        await override.aclose()

    response = world_client.post(path, headers=owner, json={
        "wrestler_id": "rival", "kind": kind, "salary_offered": 3000,
    })
    assert response.status_code == 201, response.text
    days = 1 if kind == "buyout" else 2
    tick = world_client.post(f"/game/worlds/home/tick?days={days}", headers=owner)
    assert tick.status_code == 200, tick.text
    assert world_client.get(path, headers=owner).json()["offers"][0]["status"] == "accepted"

    override = app.dependency_overrides[get_db]()
    try:
        db = await anext(override)
        seller_title = await db.get(ChampionshipDB, "title-rival-fed")
        buyer_title = await db.get(ChampionshipDB, "title-home-fed")
        await db.refresh(seller_title, ["history"])
        await db.refresh(buyer_title, ["history"])
        assert (seller_title.current_holder_id, seller_title.current_reign_start, seller_title.defenses) == (None, None, 0)
        assert (seller_title.history[0].reign_end, seller_title.history[0].how_lost) == (
            tick.json()["current_game_date"], "vacated",
        )
        assert buyer_title.current_holder_id == "rival"
        assert buyer_title.history[0].reign_end is None
    finally:
        await override.aclose()
