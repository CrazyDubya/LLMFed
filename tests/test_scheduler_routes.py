"""HTTP authorization tests for the auto-scheduler controls."""

from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import auto_scheduler
from models.db_models import Base
from models.game_models import PlayerDB, UserDB, WorldDB


@pytest_asyncio.fixture
async def scheduler_client(tmp_path, monkeypatch):
    db_path = tmp_path / "scheduler.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        headers = {}
        for username, role in (("member", "player"), ("outsider", "player"), ("admin", "admin")):
            db.add(UserDB(
                id=username, username=username, email=f"{username}@example.test",
                password_hash="unused", role=role,
            ))
            headers[username] = {"Authorization": f"Bearer {create_access_token({'sub': username})}"}
        db.add_all([WorldDB(id="target", name="Target"), WorldDB(id="other", name="Other")])
        db.flush()
        db.add_all([
            PlayerDB(user_id="member", world_id="target", player_type="promoter"),
            PlayerDB(user_id="outsider", world_id="other", player_type="promoter"),
        ])

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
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
    engine.dispose()


@pytest.mark.parametrize("action", ["start", "stop", "interval"])
def test_global_controls_require_admin(scheduler_client, action):
    client, headers = scheduler_client
    if action == "stop":
        assert client.post("/scheduler/start", headers=headers["admin"]).status_code == 200
    before = client.get("/scheduler/status", headers=headers["admin"]).json()

    response = client.post(
        f"/scheduler/{action}", json={"interval_seconds": 120}, headers=headers["outsider"],
    )

    assert response.status_code == 403, response.text
    after = client.get("/scheduler/status", headers=headers["admin"]).json()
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
    status = client.get("/scheduler/status", headers=headers["admin"])
    assert status.status_code == 200
    assert status.json()["paused_worlds"] == (["target"] if action == "resume" else [])


def test_scheduler_status_requires_admin(scheduler_client):
    client, headers = scheduler_client
    for caller in ("outsider", "member"):
        response = client.get("/scheduler/status", headers=headers[caller])
        assert response.status_code == 403, response.text
    admin_response = client.get("/scheduler/status", headers=headers["admin"])
    assert admin_response.status_code == 200, admin_response.text


def test_member_can_pause_and_resume_world(scheduler_client):
    client, headers = scheduler_client
    for action, result, paused_worlds in (
        ("pause", "paused", ["target"]), ("resume", "resumed", []),
    ):
        response = client.post(f"/scheduler/{action}/target", headers=headers["member"])
        assert response.status_code == 200, response.text
        assert response.json() == {result: "target"}
        status = client.get("/scheduler/status", headers=headers["admin"])
        assert status.status_code == 200
        assert status.json()["paused_worlds"] == paused_worlds
