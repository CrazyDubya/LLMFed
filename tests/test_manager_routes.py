"""HTTP regression tests for manager creation."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.db_models import Base
from models.game_models import ManagerDB, PlayerDB, WorldDB


@pytest.fixture
async def manager_api(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with sessions.begin() as db:
        db.add(WorldDB(id="manager-world", name="Manager World"))
        db.add(PlayerDB(user_id="manager-user", world_id="manager-world", player_type="wrestler"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id="manager-user"))
    try:
        with TestClient(app, base_url="http://localhost") as client:
            yield client, sessions
    finally:
        await engine.dispose()


async def test_create_manager_missing_world(manager_api):
    client, sessions = manager_api
    response = client.post("/game/worlds/missing-world/managers", json={"name": "Orphan Manager"})
    async with sessions() as db:
        count = (await db.scalar(select(func.count()).select_from(ManagerDB)) or 0)
    assert (response.status_code, count) == (404, 0), response.text
    assert response.json()["message"] == "World not found"


async def test_create_manager_existing_world(manager_api):
    client, sessions = manager_api
    response = client.post("/game/worlds/manager-world/managers", json={"name": "Valid Manager"})
    assert response.status_code == 201, response.text
    assert response.json()["name"] == "Valid Manager"
    async with sessions() as db:
        manager = (await db.scalars(select(ManagerDB))).one()
        assert manager.id == response.json()["id"]
        assert manager.world_id == "manager-world"
