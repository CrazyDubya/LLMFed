from sqlalchemy.pool import NullPool
"""HTTP authorization tests for the auto-scheduler controls."""

from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import auto_scheduler
from models.db_models import Base
from models.game_models import PlayerDB, UserDB, WorldDB


@pytest_asyncio.fixture
async def scheduler_client(tmp_path, monkeypatch):
    db_path = tmp_path / "scheduler.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        headers = {}
        for username, role in (("member", "player"), ("outsider", "player"), ("admin", "admin")):
            db.add(UserDB(
                id=username, username=username, email=f"{username}@example.test",
                password_hash="unused", role=role,
            ))
            headers[username] = {"Authorization": f"Bearer {create_access_token({'sub': username})}"}
        db.add_all([WorldDB(id="target", name="Target"), WorldDB(id="other", name="Other")])
        await db.flush()
        db.add_all([
            PlayerDB(user_id="member", world_id="target", player_type="promoter"),
            PlayerDB(user_id="outsider", world_id="other", player_type="promoter"),
        ])

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    scheduler = auto_scheduler.AutoScheduler()
    monkeypatch.setattr(scheduler, "_tick_all_worlds", AsyncMock())
    monkeypatch.setattr(auto_scheduler, "scheduler", scheduler)
    with TestClient(app, base_url="http://localhost") as client:
        try:
            yield client, headers
        finally:
            client.portal.call(scheduler.stop)
    await auth_engine.dispose()
    await engine.dispose()


@pytest.mark.parametrize("action", ["start", "stop", "interval"])
def test_global_controls_require_admin(scheduler_client, action):
    client, headers = scheduler_client
    if action == "stop":
        assert client.post("/scheduler/start", headers=headers["admin"]).status_code == 200
    before = client.get("/scheduler/status", headers=headers["outsider"]).json()

    response = client.post(
        f"/scheduler/{action}", json={"interval_seconds": 120}, headers=headers["outsider"],
    )

    assert response.status_code == 403, response.text
    after = client.get("/scheduler/status", headers=headers["outsider"]).json()
    assert after["running"] == before["running"]
    assert after["interval_seconds"] == before["interval_seconds"]


def test_admin_can_control_scheduler(scheduler_client):
    client, headers = scheduler_client
    admin = headers["admin"]
    response = client.post("/scheduler/start", json={"interval_seconds": 120}, headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()["running"] is True
    assert response.json()["interval_seconds"] == 120

    response = client.post("/scheduler/interval", json={"interval_seconds": 180}, headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()["interval_seconds"] == 180

    response = client.post("/scheduler/stop", headers=admin)
    assert response.status_code == 200, response.text
    assert response.json()["running"] is False


@pytest.mark.parametrize("caller", ["outsider", "admin"])
@pytest.mark.parametrize("action", ["pause", "resume"])
def test_world_controls_require_membership(scheduler_client, caller, action):
    client, headers = scheduler_client
    if action == "resume":
        assert client.post("/scheduler/pause/target", headers=headers["member"]).status_code == 200

    response = client.post(f"/scheduler/{action}/target", headers=headers[caller])

    assert response.status_code == 403, response.text
    status = client.get("/scheduler/status", headers=headers[caller])
    assert status.status_code == 200
    assert status.json()["paused_worlds"] == (["target"] if action == "resume" else [])


def test_member_can_pause_and_resume_world(scheduler_client):
    client, headers = scheduler_client
    for action, result, paused_worlds in (
        ("pause", "paused", ["target"]), ("resume", "resumed", []),
    ):
        response = client.post(f"/scheduler/{action}/target", headers=headers["member"])
        assert response.status_code == 200, response.text
        assert response.json() == {result: "target"}
        status = client.get("/scheduler/status", headers=headers["outsider"])
        assert status.status_code == 200
        assert status.json()["paused_worlds"] == paused_worlds
