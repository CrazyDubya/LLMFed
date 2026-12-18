from sqlalchemy.pool import NullPool
"""HTTP tests for private wrestler career goals."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from models.db_models import Base
from models.game_models import GameWrestlerDB, PlayerDB, UserDB, WorldDB, WrestlerGoalDB


@pytest_asyncio.fixture
async def career_client(tmp_path, monkeypatch, request):
    db_path = tmp_path / "career.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    popularity, morale = getattr(request, "param", (30, 75))
    async with sessions.begin() as db:
        db.add_all([
            WorldDB(id="world", name="Career World", current_game_date="2026-06-17"),
            UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"),
            UserDB(id="rival", username="rival", email="rival@example.test", password_hash="unused"),
        ])
        await db.flush()
        db.add_all([
            GameWrestlerDB(id="summit", world_id="world", name="Alex Summit", popularity=popularity, morale=morale),
            GameWrestlerDB(id="rivers", world_id="world", name="Jordan Rivers"),
        ])
        await db.flush()
        db.add_all([
            PlayerDB(user_id="owner", world_id="world", player_type="wrestler", wrestler_id="summit"),
            PlayerDB(user_id="rival", world_id="world", player_type="wrestler", wrestler_id="rivers"),
            WrestlerGoalDB(id=2, wrestler_id="summit", goal_type="win_title", status="completed", progress=100),
        ])
        if hasattr(request, "param"):
            db.add(WrestlerGoalDB(id=3, wrestler_id="summit", goal_type="earn_respect"))
        else:
            db.add(WrestlerGoalDB(id=1, wrestler_id="summit", goal_type="prove_myself", progress=20, frustration=19))

    async def override_sync_db():
        async with sessions() as db:
            yield db

    async def override_auth_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_sync_db)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_auth_db)
    try:
        with TestClient(app, base_url="http://localhost", headers=_auth("owner")) as client:
            yield client
    finally:
        await engine.dispose()
        await auth_engine.dispose()


def _auth(user_id):
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}


def test_player_reads_only_their_own_active_goals(career_client):
    response = career_client.get("/game/wrestlers/summit/goals")
    assert response.status_code == 200
    assert response.json() == [{"id": 1, "goal_type": "prove_myself", "progress": 20}]

    assert career_client.get("/game/wrestlers/summit/goals", headers=_auth("rival")).status_code == 404
    assert career_client.get("/game/wrestlers/missing/goals").status_code == 404
    response = career_client.get("/game/wrestlers/rivers/goals", headers=_auth("rival"))
    assert response.status_code == 200
    assert response.json() == []


def test_player_goal_progress_reflects_the_thursday_tick(career_client):
    path = "/game/wrestlers/summit/goals"
    assert career_client.get(path).json()[0]["progress"] == 20

    tick = career_client.post("/game/worlds/world/tick")
    assert tick.status_code == 200, tick.text
    assert tick.json()["current_game_date"] == "2026-06-18"
    assert career_client.get(path).json() == [{"id": 1, "goal_type": "prove_myself", "progress": 60}]


@pytest.mark.parametrize(
    "career_client,expected_progress", [((55, 65), 95), ((65, 55), 95), ((60, 60), None)],
    indirect=["career_client"], ids=["low-popularity", "low-morale", "both-met"],
)
def test_earn_respect_progress_requires_both_thresholds(career_client, expected_progress):
    tick = career_client.post("/game/worlds/world/tick")
    assert tick.status_code == 200, tick.text
    assert tick.json()["current_game_date"] == "2026-06-18"

    response = career_client.get("/game/wrestlers/summit/goals")
    assert response.status_code == 200
    assert response.json() == (
        [] if expected_progress is None else [{"id": 3, "goal_type": "earn_respect", "progress": expected_progress}]
    )
