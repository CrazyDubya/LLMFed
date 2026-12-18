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
from models.game_models import ChampionshipDB, ChampionshipHistoryDB, UserDB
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
        ivy = _create_wrestler(db, name="Ivy Steel")
        nova = _create_wrestler(db, name="Nova Reyes")
        world = ChampionshipDB(
            id="world-title", world_id="world1", federation_id=fed.id, name="World Championship",
            current_holder_id=ivy.id, current_reign_start="2026-01-01", defenses=0,
        )
        tv = ChampionshipDB(id="tv-title", world_id="world1", federation_id=fed.id, name="TV Championship")
        db.add_all([world, tv])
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
        ids = {"ivy": ivy.id, "nova": nova.id}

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
