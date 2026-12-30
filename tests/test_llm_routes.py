"""HTTP tests for per-world LLM settings and usage."""

import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import llm_policy
from models.core_models import WorldStateDB
from models.db_models import Base
from models.game_models import GameWrestlerDB, PlayerDB, UserDB, WorldDB


@pytest_asyncio.fixture
async def llm_client(tmp_path, monkeypatch):
    db_path = tmp_path / "llm.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        member = UserDB(username="member", email="member@example.test", password_hash="unused")
        outsider = UserDB(username="outsider", email="outsider@example.test", password_hash="unused")
        db.add_all([member, outsider, WorldDB(id="llm-world", name="LLM World",
                                              world_config={"difficulty": "hard"})])
        db.flush()
        db.add(GameWrestlerDB(id="llm-wrestler", world_id="llm-world", name="The Voice"))
        db.add(PlayerDB(user_id=member.id, world_id="llm-world", player_type="wrestler",
                        wrestler_id="llm-wrestler"))
        member_token = create_access_token({"sub": member.id})
        outsider_token = create_access_token({"sub": outsider.id})

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    client.member = {"Authorization": f"Bearer {member_token}"}
    client.outsider = {"Authorization": f"Bearer {outsider_token}"}
    client.sessions = sessions
    try:
        yield client
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


URL = "/game/worlds/llm-world/llm-settings"


def test_get_settings_defaults(llm_client):
    response = llm_client.get(URL, headers=llm_client.member)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["settings"] == {"mode": "off", "daily_budget_usd": 1.0, "overrides": {},
                                "big_nights": "yours", "big_night_share": 0.3}
    assert body["modes"] == ["off", "key_moments", "full"]
    assert "promo" in body["key_moment_features"]
    assert body["server_enabled"] is False


def test_settings_need_auth_and_a_real_world(llm_client):
    assert llm_client.get(URL).status_code == 401
    missing = llm_client.get("/game/worlds/nope/llm-settings", headers=llm_client.member)
    assert missing.status_code == 404


def test_a_world_cannot_go_past_what_the_server_allows(llm_client, monkeypatch):
    member = llm_client.member
    for ask in ({"daily_budget_usd": 1.01}, {"clear_daily_budget": True}):
        response = llm_client.put(URL, headers=member, json=ask)
        assert response.status_code == 422
        assert response.json()["message"] == "A world on this server can spend at most $1.00 a day on AI."
    assert llm_client.put(URL, headers=member, json={"daily_budget_usd": 0.4}).json()["settings"]["daily_budget_usd"] == 0.4

    # A setting from before the server had a maximum counts as the maximum.
    with llm_client.sessions.begin() as db:
        llm_policy.set_settings(db.get(WorldDB, "llm-world"), {"mode": "full", "daily_budget_usd": None})
    usage = llm_client.get("/game/worlds/llm-world/llm-usage", headers=member).json()
    assert (usage["today"]["budget_usd"], usage["world_budget_max_usd"], usage["server_budget_reached"]) == (1.0, 1.0, False)
    monkeypatch.setenv(llm_policy.WORLD_MAX_ENV, "3")
    assert llm_client.get(URL, headers=member).json()["settings"]["daily_budget_usd"] == 3.0


def test_member_can_update_and_partial_updates_keep_fields(llm_client, monkeypatch):
    monkeypatch.setenv(llm_policy.WORLD_MAX_ENV, "none")
    response = llm_client.put(URL, headers=llm_client.member, json={
        "mode": "key_moments", "daily_budget_usd": 2.5, "overrides": {"social": True},
    })
    assert response.status_code == 200, response.text
    assert response.json()["settings"] == {
        "mode": "key_moments", "daily_budget_usd": 2.5, "overrides": {"social": True},
        "big_nights": "yours", "big_night_share": 0.3,
    }
    response = llm_client.put(URL, headers=llm_client.member, json={"mode": "full"})
    assert response.json()["settings"]["daily_budget_usd"] == 2.5
    response = llm_client.put(URL, headers=llm_client.member, json={"clear_daily_budget": True})
    assert response.json()["settings"]["daily_budget_usd"] is None

    with llm_client.sessions() as db:
        config = db.get(WorldDB, "llm-world").world_config
        assert config["difficulty"] == "hard"
        assert config["llm"]["mode"] == "full"


def test_outsider_cannot_update(llm_client):
    response = llm_client.put(URL, headers=llm_client.outsider, json={"mode": "full"})
    assert response.status_code == 403, response.text


def test_update_rejects_bad_input(llm_client):
    bad_mode = llm_client.put(URL, headers=llm_client.member, json={"mode": "max"})
    assert bad_mode.status_code == 422
    bad_feature = llm_client.put(URL, headers=llm_client.member, json={"overrides": {"vibes": True}})
    assert bad_feature.status_code == 422
    negative = llm_client.put(URL, headers=llm_client.member, json={"daily_budget_usd": -1})
    assert negative.status_code == 422


def test_usage_report(llm_client):
    with llm_client.sessions.begin() as db:
        db.add(WorldStateDB(world_id="llm-world", key="llm_usage", value={
            "2026-01-02": {"calls": 2, "cost_usd": 0.4, "by_feature": {}},
            "2026-01-01": {"calls": 1, "cost_usd": 0.1, "by_feature": {}},
        }))
    response = llm_client.get("/game/worlds/llm-world/llm-usage?days=1", headers=llm_client.member)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["using_templates"] is True
    assert body["today"]["calls"] == 0
    assert [h["date"] for h in body["history"]] == ["2026-01-02"]
    assert llm_client.get("/game/worlds/llm-world/llm-usage?days=0",
                          headers=llm_client.member).status_code == 400


def test_promo_route_follows_the_world_setting(llm_client, monkeypatch, fake_llm):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    promo = {"wrestler_id": "llm-wrestler", "promo_type": "in_ring"}
    response = llm_client.post("/game/worlds/llm-world/promos", headers=llm_client.member, json=promo)
    assert response.status_code == 201, response.text
    assert fake_llm.calls == [], "a world left off must not call the LLM"

    llm_client.put(URL, headers=llm_client.member, json={"mode": "key_moments"})
    fake_llm.queue("Nobody talks like The Voice. Nobody walks like The Voice. Tonight you listen.")
    response = llm_client.post("/game/worlds/llm-world/promos", headers=llm_client.member, json=promo)
    assert response.status_code == 201, response.text
    assert len(fake_llm.calls) == 1
    assert response.json()["content"].startswith("Nobody talks like The Voice")

    usage = llm_client.get("/game/worlds/llm-world/llm-usage", headers=llm_client.member).json()
    assert usage["today"]["by_feature"] == {"promo": {"calls": 1, "cost_usd": 0.0}}


def test_llm_test_route_probes_and_enforces_access_and_rate_limit(llm_client, monkeypatch):
    from api_gateway.routes import llm_routes

    llm_routes.reset_llm_test_rate_limit()
    test_url = "/game/worlds/llm-world/llm-test"

    assert llm_client.post(test_url).status_code == 401
    assert llm_client.post("/game/worlds/nope/llm-test", headers=llm_client.member).status_code == 404
    assert llm_client.post(test_url, headers=llm_client.outsider).status_code == 403

    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.setenv("LLMFED_LLM_PROVIDER", "fake")

    res = llm_client.post(test_url, headers=llm_client.member)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["world_id"] == "llm-world"
    assert body["server_enabled"] is True
    assert body["ok"] is True
    assert body["active_provider"] == "fake"
    assert body["providers"][0]["reachable"] is True
    assert body["providers"][0]["latency_ms"] == 0.0

    # Remaining requests up to the per-user limit succeed, then 429 is returned.
    for _ in range(llm_routes.LLM_TEST_RATE_LIMIT - 1):
        assert llm_client.post(test_url, headers=llm_client.member).status_code == 200
    limited = llm_client.post(test_url, headers=llm_client.member)
    assert limited.status_code == 429
    assert "Too many connection tests" in limited.text
    llm_routes.reset_llm_test_rate_limit()
