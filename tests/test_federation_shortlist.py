"""Scouting boards follow the federation, not an individual promoter."""

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service.snapshot_service import create_snapshot, restore_snapshot
from models.game_models import Base, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, UserDB, WorldDB


HOME = "/game/federations/home-fed/scouting-shortlist"


def auth(user):
    return {"Authorization": f"Bearer {create_access_token({'sub': user})}"}


@pytest_asyncio.fixture
async def scouting(tmp_path, monkeypatch):
    path = tmp_path / "scouting.db"
    engine = create_engine(f"sqlite:///{path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    sessions = sessionmaker(engine, autoflush=False)
    auth_sessions = async_sessionmaker(auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        db.add_all([WorldDB(id="home", name="Home"), WorldDB(id="away", name="Away")])
        db.add_all([
            UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="unused")
            for user in ("promoter", "co-promoter", "rival")
        ])
        db.flush()
        db.add_all([
            GameFederationDB(id="home-fed", world_id="home", name="Summit"),
            GameFederationDB(id="rival-fed", world_id="home", name="Iron Circuit"),
            GameFederationDB(id="away-fed", world_id="away", name="Summit"),
            GameWrestlerDB(id="prospect", world_id="home", name="Nova Reyes"),
            GameWrestlerDB(id="away-prospect", world_id="away", name="Nova Reyes"),
        ])
        db.flush()
        db.add_all([
            PlayerDB(user_id=user, world_id=world, player_type="promoter", federation_id=federation)
            for user, world, federation in (
                ("promoter", "home", "home-fed"),
                ("co-promoter", "home", "home-fed"),
                ("rival", "home", "rival-fed"),
                ("promoter", "away", "away-fed"),
            )
        ])

    def sync_db():
        with sessions() as db:
            yield db

    async def async_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, sync_db)
    monkeypatch.setitem(app.dependency_overrides, get_db, async_db)
    with TestClient(app, base_url="http://localhost") as client:
        yield client, sessions
    await auth_engine.dispose()
    engine.dispose()


def _basic(rows):
    """The shortlist without its scouting report, which test_scouting_uncertainty covers."""
    keys = ("wrestler_id", "wrestler_name", "status", "signed_federation_name")
    return [{k: row[k] for k in keys} for row in rows]

def test_shortlist_is_shared_but_isolated_by_federation_and_world(scouting):
    client, _ = scouting
    for _ in range(2):
        res = client.post(HOME, json={"wrestler_id": "prospect"}, headers=auth("promoter"))
        assert res.status_code == 204, res.text
    board = client.get(HOME, headers=auth("co-promoter"))
    assert board.status_code == 200, board.text
    assert _basic(board.json()) == [
        {"wrestler_id": "prospect", "wrestler_name": "Nova Reyes", "status": "free_agent", "signed_federation_name": None},
    ]
    assert board.json()[0]["scout_level"] == 0 and board.json()[0]["report"]["exact"] is False
    res = client.get("/game/federations/away-fed/scouting-shortlist", headers=auth("promoter"))
    assert res.status_code == 200, res.text
    assert res.json() == []
    # A rival promotion's shortlist is private to it.
    assert client.get("/game/federations/rival-fed/scouting-shortlist", headers=auth("promoter")).status_code == 404
    assert client.delete(f"{HOME}/prospect", headers=auth("rival")).status_code == 403
    assert client.delete(f"{HOME}/prospect", headers=auth("co-promoter")).status_code == 204
    assert client.get(HOME, headers=auth("promoter")).json() == []


def test_shortlist_rejects_unauthorized_and_cross_world_adds(scouting):
    client, _ = scouting
    assert client.post(HOME, json={"wrestler_id": "prospect"}, headers=auth("rival")).status_code == 403
    assert client.post(HOME, json={"wrestler_id": "away-prospect"}, headers=auth("promoter")).status_code == 404
    assert client.delete(f"{HOME}/away-prospect", headers=auth("promoter")).status_code == 404
    assert client.get(HOME, headers=auth("promoter")).json() == []


def test_shortlisted_prospect_remains_when_rival_signs(scouting):
    client, sessions = scouting
    assert client.post(HOME, json={"wrestler_id": "prospect"}, headers=auth("promoter")).status_code == 204
    with sessions.begin() as db:
        db.add(ContractDB(world_id="home", federation_id="rival-fed", wrestler_id="prospect", start_date="2026-01-01"))
    assert client.get("/game/worlds/home/free-agents", headers=auth("promoter")).json() == []
    assert _basic(client.get(HOME, headers=auth("promoter")).json()) == [
        {"wrestler_id": "prospect", "wrestler_name": "Nova Reyes", "status": "signed",
         "signed_federation_name": "Iron Circuit"},
    ]
    assert client.post(
        "/game/federations/rival-fed/scouting-shortlist", json={"wrestler_id": "prospect"}, headers=auth("rival"),
    ).status_code == 409
    assert client.delete(f"{HOME}/prospect", headers=auth("co-promoter")).status_code == 204


def test_snapshot_branches_shortlist_with_its_federation_and_wrestler(scouting):
    client, sessions = scouting
    assert client.post(HOME, json={"wrestler_id": "prospect"}, headers=auth("promoter")).status_code == 204
    with sessions() as db:
        snapshot = create_snapshot(db, "home")["data"]
        promoter = db.query(PlayerDB).filter_by(user_id="promoter", world_id="home").one()
        branch = restore_snapshot(db, snapshot, branch_player=promoter)["world_id"]
        federation_id = db.query(GameFederationDB).filter_by(world_id=branch, name="Summit").one().id
        wrestler_id = db.query(GameWrestlerDB).filter_by(world_id=branch, name="Nova Reyes").one().id
    response = client.get(f"/game/federations/{federation_id}/scouting-shortlist", headers=auth("promoter"))
    assert response.status_code == 200, response.text
    assert wrestler_id != "prospect"
    assert [item["wrestler_id"] for item in response.json()] == [wrestler_id]
