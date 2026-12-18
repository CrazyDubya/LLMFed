"""HTTP regression tests for the wrestler dashboard detail endpoint."""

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
        db.add(WorldDB(id="injury-world", name="Injury World"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="injury-user"))
    try:
        with TestClient(app, base_url="http://localhost") as client:
            yield client, sessions
    finally:
        await engine.dispose()


@pytest.mark.parametrize("return_date", ["2026-03-12", None])
async def test_wrestler_detail_injury_return_date(wrestler_api, return_date):
    client, sessions = wrestler_api
    async with sessions.begin() as db:
        db.add(GameWrestlerDB(
            id="injured-wrestler", world_id="injury-world", name="Recovery Star",
            is_injured=return_date is not None, injury_return_date=return_date,
        ))

    response = client.get("/game/wrestlers/injured-wrestler")

    assert response.status_code == 200, response.text
    wrestler = response.json()["wrestler"]
    assert wrestler["injury_return_date"] == return_date
    assert wrestler["is_injured"] is (return_date is not None)


def test_wrestler_detail_missing(wrestler_api):
    client, _ = wrestler_api
    response = client.get("/game/wrestlers/missing-wrestler")
    assert response.status_code == 404, response.text
