"""HTTP regression coverage for wrestler career data."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.db_models import Base
from models.game_models import GameWrestlerDB, WorldDB


@pytest.fixture
async def wrestler_api(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with sessions.begin() as db:
        db.add(WorldDB(id="career-world", name="Career World"))
        db.add(GameWrestlerDB(id="veteran", world_id="career-world", name="Veteran", experience_years=7))
        db.add(GameWrestlerDB(id="rookie", world_id="career-world", name="Rookie"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="career-user"))
    try:
        with TestClient(app, base_url="http://localhost") as client:
            yield client
    finally:
        await engine.dispose()


@pytest.mark.parametrize("wrestler_id,years", [("veteran", 7), ("rookie", 0)])
def test_wrestler_detail_includes_experience_years(wrestler_api, wrestler_id, years):
    response = wrestler_api.get(f"/game/wrestlers/{wrestler_id}")
    assert response.status_code == 200, response.text
    assert response.json()["wrestler"]["experience_years"] == years


def test_missing_wrestler(wrestler_api):
    assert wrestler_api.get("/game/wrestlers/missing").status_code == 404
