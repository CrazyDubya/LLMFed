"""HTTP tests for the bounded championship reign history read."""

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from core_engine.match_aftermath import process_match_aftermath
from models.core_models import WorldSpectatorDB
from models.db_models import Base
from models.game_models import ChampionshipDB, ChampionshipHistoryDB, ContractDB, UserDB
from tests.test_phase3 import (
    _create_completed_match, _create_fed, _create_world, _create_wrestler,
)


@pytest_asyncio.fixture
async def history_client(tmp_path, monkeypatch):
    db_path = tmp_path / "titles.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        db.add(UserDB(id="viewer", username="viewer", email="viewer@example.test", password_hash="unused"))
        _create_world(db)
        db.add(WorldSpectatorDB(world_id="world1", user_id="viewer"))
        fed = _create_fed(db)
        rival_fed = _create_fed(db, name="RivalFed")
        ivy = _create_wrestler(db, name="Ivy Steel")
        nova = _create_wrestler(db, name="Nova Reyes")
        outsider = _create_wrestler(db, name="Atlas Vance")
        db.add_all([
            ContractDB(
                world_id="world1", wrestler_id=nova.id, federation_id=fed.id,
                salary_weekly=1000, start_date="2026-01-01", status="active",
            ),
            ContractDB(
                world_id="world1", wrestler_id=outsider.id, federation_id=rival_fed.id,
                salary_weekly=1000, start_date="2026-01-01", status="active",
            ),
        ])
        world = ChampionshipDB(
            id="world-title", world_id="world1", federation_id=fed.id, name="World Championship",
            current_holder_id=ivy.id, current_reign_start="2026-01-01", defenses=0,
        )
        openweight = ChampionshipDB(
            id="openweight-title", world_id="world1", federation_id=fed.id, name="Openweight Championship",
            current_holder_id=outsider.id, current_reign_start="2026-01-01", defenses=2,
        )
        tv = ChampionshipDB(id="tv-title", world_id="world1", federation_id=fed.id, name="TV Championship")
        db.add_all([world, openweight, tv])
        db.flush()
        db.add(ChampionshipHistoryDB(
            championship_id=world.id, wrestler_id=ivy.id, reign_start="2026-01-01", defenses=0,
        ))
        db.flush()
        for game_date, winner in (("2026-01-08", ivy), ("2026-01-15", nova), ("2026-01-22", nova)):
            match = _create_completed_match(
                db, "world1", ivy.id, nova.id, winner.id,
                is_title_match=True, championship_id=world.id,
            )
            process_match_aftermath(db, match, game_date)
            db.flush()
        ids = {"fed": fed.id, "ivy": ivy.id, "nova": nova.id, "outsider": outsider.id}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': 'viewer'})}"}
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
        yield client, headers, ids
    await auth_engine.dispose()
    engine.dispose()


def test_history_lists_open_reign_first_then_prior_reigns(history_client):
    client, headers, ids = history_client
    response = client.get("/game/championships/world-title/history", headers=headers)
    assert response.status_code == 200, response.text
    assert [
        {key: reign[key] for key in ("wrestler_id", "wrestler_name", "reign_start", "reign_end", "defenses", "how_lost")}
        for reign in response.json()
    ] == [
        {"wrestler_id": ids["nova"], "wrestler_name": "Nova Reyes", "reign_start": "2026-01-15",
         "reign_end": None, "defenses": 1, "how_lost": None},
        {"wrestler_id": ids["ivy"], "wrestler_name": "Ivy Steel", "reign_start": "2026-01-01",
         "reign_end": "2026-01-15", "defenses": 1, "how_lost": "pinfall"},
    ]


def test_history_is_bounded_by_limit(history_client):
    client, headers, ids = history_client
    response = client.get("/game/championships/world-title/history", params={"limit": 1}, headers=headers)
    assert response.status_code == 200
    assert [reign["wrestler_id"] for reign in response.json()] == [ids["nova"]]
    response = client.get("/game/championships/world-title/history", params={"limit": 101}, headers=headers)
    assert response.status_code == 422


def test_vacant_title_has_empty_history(history_client):
    client, headers, _ = history_client
    response = client.get("/game/championships/tv-title/history", headers=headers)
    assert response.status_code == 200
    assert response.json() == []


def test_unknown_title_is_not_found(history_client):
    client, headers, _ = history_client
    response = client.get("/game/championships/missing/history", headers=headers)
    assert response.status_code == 404
    assert response.json()["message"] == "Championship not found"


def test_list_championships_includes_holder_name_for_roster_outside_and_vacant(history_client):
    client, headers, ids = history_client
    response = client.get(f"/game/federations/{ids['fed']}/championships", headers=headers)
    assert response.status_code == 200, response.text
    by_id = {c["id"]: c for c in response.json()}
    assert by_id["world-title"]["current_holder_id"] == ids["nova"]
    assert by_id["world-title"]["holder_name"] == "Nova Reyes"
    assert by_id["openweight-title"]["current_holder_id"] == ids["outsider"]
    assert by_id["openweight-title"]["holder_name"] == "Atlas Vance"
    assert by_id["tv-title"]["current_holder_id"] is None
    assert by_id["tv-title"]["holder_name"] is None
