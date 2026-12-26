"""HTTP tests for promo submission."""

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
    ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, PromoDB, UserDB, WorldDB,
)


@pytest_asyncio.fixture
async def promo_client(tmp_path, monkeypatch):
    db_path = tmp_path / "promos.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        user = UserDB(username="promo-player", email="promo@example.test", password_hash="unused")
        db.add_all([user, WorldDB(id="promo-world", name="Promo World", current_game_date="2026-01-10")])
        db.flush()
        db.add(GameWrestlerDB(id="promo-wrestler", world_id="promo-world", name="The Hero"))
        db.add(PlayerDB(user_id=user.id, world_id="promo-world", player_type="wrestler", wrestler_id="promo-wrestler"))
        token = create_access_token({"sub": user.id})

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"},
                        raise_server_exceptions=False)
    try:
        yield client
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_submit_promo_missing_world(promo_client):
    response = promo_client.post("/game/worlds/missing-world/promos", json={
        "wrestler_id": "promo-wrestler", "player_content": "I'll see you in the ring.",
    })
    assert response.status_code == 404, response.text
    assert response.json()["message"] == "World not found"


def test_submit_promo_existing_world(promo_client):
    response = promo_client.post("/game/worlds/promo-world/promos", json={
        "wrestler_id": "promo-wrestler", "player_content": "I'll see you in the ring.",
    })
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["content"] == "I'll see you in the ring."
    assert body["game_date"] == "2026-01-10"
    assert body["is_player_written"] is True


def test_submit_promo_missing_wrestler(promo_client):
    response = promo_client.post("/game/worlds/promo-world/promos", json={"wrestler_id": "missing-wrestler"})
    assert response.status_code == 404, response.text
    assert response.json()["message"] == "Wrestler not found"


@pytest_asyncio.fixture
async def shared_promo_env(tmp_path, monkeypatch):
    db_path = tmp_path / "shared_promos.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)

    with sessions.begin() as db:
        for uid, role in [
            ("wrestler-owner", "player"),
            ("other-wrestler-user", "player"),
            ("contracted-promoter", "player"),
            ("rival-promoter", "player"),
            ("admin-user", "admin"),
            ("host-user", "player"),
        ]:
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused", role=role))
        db.add(WorldDB(
            id="shared-world", name="Shared Promo World", is_multiplayer=True, max_players=8,
            current_game_date="2026-01-10",
        ))
        db.flush()
        db.add_all([
            GameFederationDB(id="home-fed", world_id="shared-world", name="Home Fed", is_npc=False),
            GameFederationDB(id="rival-fed", world_id="shared-world", name="Rival Fed", is_npc=False),
            GameFederationDB(id="npc-fed", world_id="shared-world", name="NPC Fed", is_npc=True),
            GameWrestlerDB(id="hero", world_id="shared-world", name="Hero", popularity=50),
            GameWrestlerDB(id="other-hero", world_id="shared-world", name="Other Hero", popularity=50),
            GameWrestlerDB(id="free-agent", world_id="shared-world", name="Free Agent", popularity=50),
            GameWrestlerDB(id="npc-star", world_id="shared-world", name="NPC Star", popularity=50),
        ])
        db.flush()
        db.add_all([
            PlayerDB(user_id="wrestler-owner", world_id="shared-world", player_type="wrestler", wrestler_id="hero"),
            PlayerDB(
                user_id="other-wrestler-user", world_id="shared-world", player_type="wrestler",
                wrestler_id="other-hero",
            ),
            PlayerDB(
                user_id="contracted-promoter", world_id="shared-world", player_type="promoter",
                federation_id="home-fed",
            ),
            PlayerDB(
                user_id="rival-promoter", world_id="shared-world", player_type="promoter",
                federation_id="rival-fed",
            ),
            ContractDB(
                world_id="shared-world", wrestler_id="hero", federation_id="home-fed",
                status="active", start_date="2026-01-01", salary_weekly=1000,
            ),
            ContractDB(
                world_id="shared-world", wrestler_id="npc-star", federation_id="npc-fed",
                status="active", start_date="2026-01-01", salary_weekly=1000,
            ),
        ])

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)

    def post_promo(world_id, payload, user_id=None, bot_token=None):
        headers = {}
        if user_id:
            headers["Authorization"] = f"Bearer {create_access_token({'sub': user_id})}"
        if bot_token:
            headers["X-Bot-Token"] = bot_token
        return client.post(f"/game/worlds/{world_id}/promos", json=payload, headers=headers)

    try:
        yield client, post_promo, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_authorized_speakers_can_submit_promos(shared_promo_env):
    _, post_promo, sessions = shared_promo_env
    payload = {"wrestler_id": "hero", "promo_type": "in_ring", "player_content": "This ring is mine."}

    # Wrestler's own player can post
    resp = post_promo("shared-world", payload, user_id="wrestler-owner")
    assert resp.status_code == 201, resp.text

    # Second direct promo for the same wrestler on the same game day in a shared world is rejected (409)
    resp = post_promo("shared-world", payload, user_id="contracted-promoter")
    assert resp.status_code == 409, resp.text

    # On the next game day, the wrestler's contracted promoter can post
    with sessions.begin() as db:
        db.get(WorldDB, "shared-world").current_game_date = "2026-01-11"
    resp = post_promo("shared-world", payload, user_id="contracted-promoter")
    assert resp.status_code == 201, resp.text

    # Admin can post for any wrestler in the world (including free agents / NPC wrestlers)
    for target_id in ("hero", "free-agent", "npc-star"):
        resp = post_promo(
            "shared-world",
            {"wrestler_id": target_id, "promo_type": "in_ring", "player_content": "Admin promo."},
            user_id="admin-user",
        )
        assert resp.status_code == 201, resp.text


def test_unauthorized_players_cannot_impersonate_wrestlers(shared_promo_env):
    _, post_promo, sessions = shared_promo_env

    # Rival promoter cannot post for a wrestler contracted to another federation
    resp = post_promo(
        "shared-world",
        {"wrestler_id": "hero", "promo_type": "in_ring", "player_content": "Sabotage promo."},
        user_id="rival-promoter",
    )
    assert resp.status_code == 403, resp.text

    # Another wrestler player cannot post for a different wrestler
    resp = post_promo(
        "shared-world",
        {"wrestler_id": "hero", "promo_type": "in_ring", "player_content": "Impersonation."},
        user_id="other-wrestler-user",
    )
    assert resp.status_code == 403, resp.text

    # Non-admin players cannot impersonate unsigned free agents or AI-federation wrestlers
    for caller in ("wrestler-owner", "contracted-promoter", "rival-promoter"):
        for target_id in ("free-agent", "npc-star"):
            resp = post_promo(
                "shared-world",
                {"wrestler_id": target_id, "promo_type": "in_ring", "player_content": "Unauthorized."},
                user_id=caller,
            )
            assert resp.status_code == 403, f"{caller} -> {target_id}: {resp.text}"

    # Verify no promos were created and hero popularity was not mutated
    with sessions() as db:
        assert db.query(PromoDB).filter(PromoDB.world_id == "shared-world").count() == 0
        assert db.get(GameWrestlerDB, "hero").popularity == 50


def test_rival_bot_seat_cannot_post_promo_for_host_wrestler(shared_promo_env):
    client, post_promo, sessions = shared_promo_env
    host_headers = {"Authorization": f"Bearer {create_access_token({'sub': 'host-user'})}"}

    # Host creates a shared world as a wrestler player
    created = client.post("/game/new-game", headers=host_headers, json={
        "world": {"name": "Bot Promo Arena", "is_multiplayer": True, "max_players": 4},
        "player": {"player_type": "wrestler", "wrestler_name": "Host Star"},
    })
    assert created.status_code == 201, created.text
    world_id = created.json()["world_id"]
    host_wrestler_id = created.json()["wrestler_id"]

    # Host creates a rival bot seat with its own federation
    bot = client.post(f"/game/worlds/{world_id}/bots", headers=host_headers, json={"name": "RivalBot"})
    assert bot.status_code == 201, bot.text
    bot_token = bot.json()["token"]
    bot_fed_id = bot.json()["bot"]["federation_id"]

    # Rival bot seat must receive 403 when attempting to submit a promo as the host's wrestler
    resp = post_promo(
        world_id,
        {
            "wrestler_id": host_wrestler_id,
            "promo_type": "in_ring",
            "player_content": "marker-promo-text",
        },
        bot_token=bot_token,
    )
    assert resp.status_code == 403, resp.text

    # Add a wrestler contracted to the bot's own federation, plus a free agent
    with sessions.begin() as db:
        db.add_all([
            GameWrestlerDB(id="bot-roster-star", world_id=world_id, name="Bot Star", popularity=50),
            GameWrestlerDB(id="bot-world-fa", world_id=world_id, name="Unsignable FA", popularity=50),
        ])
        db.flush()
        db.add(ContractDB(
            world_id=world_id, wrestler_id="bot-roster-star", federation_id=bot_fed_id,
            status="active", start_date="2026-01-01", salary_weekly=1000,
        ))

    # Bot seat cannot impersonate a free agent
    resp = post_promo(
        world_id,
        {"wrestler_id": "bot-world-fa", "promo_type": "in_ring", "player_content": "FA hijack"},
        bot_token=bot_token,
    )
    assert resp.status_code == 403, resp.text

    # Bot seat can still submit promos for wrestlers contracted to its own federation
    resp = post_promo(
        world_id,
        {"wrestler_id": "bot-roster-star", "promo_type": "in_ring", "player_content": "Bot roster promo."},
        bot_token=bot_token,
    )
    assert resp.status_code == 201, resp.text

