"""World write authorization regressions against the real game routes."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from models.db_models import Base
from models.game_models import (
    GameFederationDB, GameWrestlerDB, ManagerClientDB, ManagerDB, PlayerDB, StorylineDB, UserDB, WorldDB,
)


def seed_worlds(sessions):
    with sessions.begin() as db:
        db.add_all([
            WorldDB(id="home", name="Home", current_game_date="2026-01-10"),
            WorldDB(id="away", name="Away", current_game_date="2026-01-10"),
            *[
                UserDB(id=name, username=name, email=f"{name}@example.test", password_hash="unused", role=role)
                for name, role in [("member", "player"), ("outsider", "player"), ("admin", "admin")]
            ],
        ])
        db.flush()
        db.add_all([
            GameWrestlerDB(id="hero", world_id="home", name="Hero"),
            GameWrestlerDB(id="rival", world_id="home", name="Rival"),
            GameWrestlerDB(id="away-wrestler", world_id="away", name="Away Wrestler"),
            GameFederationDB(id="away-fed", world_id="away", name="Away Federation"),
            ManagerDB(id="freelance", world_id="home", name="Freelancer"),
            StorylineDB(id="story", world_id="home", name="Rivalry"),
        ])
        db.flush()
        db.add_all([
            PlayerDB(user_id="member", world_id="home", player_type="wrestler", wrestler_id="hero"),
            PlayerDB(user_id="outsider", world_id="away", player_type="promoter", federation_id="away-fed"),
            ManagerClientDB(id="bond", world_id="home", manager_id="freelance", client_wrestler_id="rival"),
        ])


@pytest_asyncio.fixture
async def world_client(tmp_path, monkeypatch):
    path = tmp_path / "world-write.db"
    engine = create_engine(f"sqlite:///{path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    sessions = sessionmaker(engine, autoflush=False)
    auth_sessions = async_sessionmaker(auth_engine)
    Base.metadata.create_all(engine)
    seed_worlds(sessions)

    def sync_db():
        with sessions() as db:
            yield db

    async def async_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, sync_db)
    monkeypatch.setitem(app.dependency_overrides, get_db, async_db)
    client = TestClient(app, base_url="http://localhost")
    try:
        yield client
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


WRITE_CASES = [
    ("POST", "/game/worlds/home/promos", {"wrestler_id": "hero", "player_content": "See you in the ring."}, 201),
    ("POST", "/game/worlds/home/managers", {"name": "New Manager"}, 201),
    ("POST", "/game/worlds/home/manager-bonds", {"manager_id": "freelance", "client_wrestler_id": "hero"}, 201),
    ("DELETE", "/game/manager-bonds/bond", None, 204),
    ("POST", "/game/worlds/home/storylines", {"name": "New Rivalry", "wrestler_ids": ["hero", "rival"]}, 201),
    ("PATCH", "/game/storylines/story", {"status": "climax"}, 200),
]


@pytest.mark.parametrize(("method", "path", "payload", "success"), WRITE_CASES)
@pytest.mark.parametrize("user", ["outsider", "member", "admin"])
def test_world_write_access(world_client, method, path, payload, success, user):
    token = create_access_token({"sub": user})
    response = world_client.request(method, path, json=payload, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == (403 if user == "outsider" else success), response.text


@pytest.mark.parametrize("resource", ["managers", "manager-bonds", "storylines"])
def test_outsider_can_read_world(world_client, resource):
    token = create_access_token({"sub": "outsider"})
    response = world_client.get(f"/game/worlds/home/{resource}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text


def test_manager_bond_requires_manager_in_world(world_client):
    token = create_access_token({"sub": "outsider"})
    response = world_client.post(
        "/game/worlds/away/manager-bonds",
        json={"manager_id": "freelance", "client_wrestler_id": "away-wrestler"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404, response.text


def test_promo_requires_wrestler_in_world(world_client):
    token = create_access_token({"sub": "member"})
    response = world_client.post(
        "/game/worlds/home/promos",
        json={"wrestler_id": "away-wrestler", "player_content": "See you in the ring."},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 404, response.text


@pytest.mark.parametrize(("path", "payload"), [
    ("/game/worlds/home/managers?federation_id=away-fed", {"name": "New Manager"}),
    ("/game/worlds/home/storylines", {"federation_id": "away-fed", "wrestler_ids": ["hero", "rival"]}),
])
def test_other_world_federation_does_not_grant_write_access(world_client, path, payload):
    token = create_access_token({"sub": "outsider"})
    response = world_client.post(path, json=payload, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403, response.text
