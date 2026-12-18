from sqlalchemy.pool import NullPool
"""HTTP tests for the creative plan: owner-only reads and edits, redrafts, and rivals' public identity."""

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from models.db_models import Base
from models.game_models import (
    BookingVisionDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, UserDB, WorldDB, WrestlerPushDB,
)

ROSTER = [("ace", "Ace", 75), ("bolt", "Bolt", 60), ("cruz", "Cruz", 45), ("dax", "Dax", 30)]


@pytest_asyncio.fixture
async def plan(tmp_path, monkeypatch):
    db_path = tmp_path / "plan.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    tokens = {}
    async with sessions.begin() as db:
        users = {name: UserDB(username=name, email=f"{name}@example.test", password_hash="unused")
                 for name in ("promoter", "rival", "outsider")}
        db.add_all([*users.values(), WorldDB(id="w", name="Plan", current_game_date="2026-04-01")])
        await db.flush()
        db.add_all([
            GameFederationDB(id="home", world_id="w", name="Home", short_name="HOM", is_npc=False),
            GameFederationDB(id="away", world_id="w", name="Away", short_name="AWY", is_npc=False),
        ])
        db.add_all([GameWrestlerDB(id=wid, world_id="w", name=name, popularity=pop, age=30)
                    for wid, name, pop in ROSTER])
        await db.flush()
        db.add_all([ContractDB(world_id="w", federation_id="home", wrestler_id=wid, start_date="2026-01-01")
                    for wid, _, _ in ROSTER])
        db.add_all([
            PlayerDB(user_id=users["promoter"].id, world_id="w", player_type="promoter", federation_id="home"),
            PlayerDB(user_id=users["rival"].id, world_id="w", player_type="promoter", federation_id="away"),
        ])
        for name, user in users.items():
            tokens[name] = {"Authorization": f"Bearer {create_access_token({'sub': user.id})}"}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def _tier(body, wid):
    return next(t["tier"] for t in body["tiers"] if any(w["id"] == wid for w in t["wrestlers"]))


async def test_owner_reads_a_drafted_plan_and_others_cannot(plan):
    client, tokens, sessions = plan
    response = client.get("/game/federations/home/vision", headers=tokens["promoter"])
    assert response.status_code == 200
    body = response.json()
    assert body["roster_size"] == 4 and not body["unplaced"]
    assert {w["id"] for t in body["tiers"] for w in t["wrestlers"]} == {wid for wid, _, _ in ROSTER}
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(BookingVisionDB).filter_by(federation_id="home")) or 0) == 1

    assert client.get("/game/federations/home/vision", headers=tokens["rival"]).status_code == 403
    assert client.get("/game/federations/home/vision", headers=tokens["outsider"]).status_code == 403
    assert client.get("/game/federations/home/vision").status_code == 401
    assert client.get("/game/federations/nope/vision", headers=tokens["promoter"]).status_code == 404


async def test_owner_moves_a_wrestler_and_bad_edits_are_refused(plan):
    client, tokens, sessions = plan
    client.get("/game/federations/home/vision", headers=tokens["promoter"])
    moved = client.put("/game/federations/home/vision", json={"tiers": {"dax": "main_event"}},
                       headers=tokens["promoter"])
    assert moved.status_code == 200 and _tier(moved.json(), "dax") == "main_event"
    assert moved.json()["adaptation_log"][0]["change"].startswith("Dax moved from")
    async with sessions() as db:
        assert (await db.scalars(select(WrestlerPushDB).filter_by(federation_id="home", wrestler_id="dax"))).one().push_tier == "main_event"

    bad = client.put("/game/federations/home/vision", json={"tiers": {"dax": "jobber", "ghost": "midcard"}},
                     headers=tokens["promoter"])
    assert bad.status_code == 422 and "isn't on your roster" in bad.json()["message"]
    again = client.get("/game/federations/home/vision", headers=tokens["promoter"]).json()
    assert _tier(again, "dax") == "main_event"
    assert client.put("/game/federations/home/vision", json={"tiers": {"dax": "jobber"}},
                      headers=tokens["rival"]).status_code == 403


def test_regenerate_redrafts_the_plan(plan):
    client, tokens, _ = plan
    client.put("/game/federations/home/vision", json={"tiers": {"dax": "main_event"}}, headers=tokens["promoter"])
    redrafted = client.post("/game/federations/home/vision/regenerate", headers=tokens["promoter"])
    assert redrafted.status_code == 200
    assert redrafted.json()["adaptation_log"][0]["change"] == "Plan redrafted by the promoter"
    assert client.post("/game/federations/home/vision/regenerate", headers=tokens["rival"]).status_code == 403


def test_rivals_read_only_the_public_identity(plan):
    client, tokens, _ = plan
    client.get("/game/federations/home/vision", headers=tokens["promoter"])
    shown = client.get("/game/federations/home/identity", headers=tokens["rival"])
    assert shown.status_code == 200
    assert set(shown.json()) == {"federation_id", "name", "identity", "long_term_goal"}
    assert shown.json()["identity"]
    assert client.get("/game/federations/home/identity", headers=tokens["outsider"]).status_code == 403
