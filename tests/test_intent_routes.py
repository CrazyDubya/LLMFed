from sqlalchemy.pool import NullPool
"""HTTP tests for the Locker Room inbox and a wrestler's own requests."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import llm_policy
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, StorylineDB, UserDB, WorldDB,
    WrestlerHistoryDB, WrestlerIntentDB,
)


@pytest_asyncio.fixture
async def inbox(tmp_path, monkeypatch):
    db_path = tmp_path / "inbox.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    auth_sessions = async_sessionmaker(bind=auth_engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    tokens = {}
    async with sessions.begin() as db:
        users = {name: UserDB(username=name, email=f"{name}@example.test", password_hash="unused")
                 for name in ("promoter", "worker", "rival", "outsider")}
        db.add_all([*users.values(), WorldDB(id="w", name="Inbox", current_game_date="2026-04-01")])
        await db.flush()
        db.add_all([
            GameFederationDB(id="home", world_id="w", name="Home", is_npc=False),
            GameFederationDB(id="away", world_id="w", name="Away", is_npc=False),
        ])
        db.add_all([GameWrestlerDB(id=wid, world_id="w", name=name, morale=70)
                    for wid, name in (("star", "Star"), ("foe", "Foe"), ("mine", "Mine"), ("abroad", "Abroad"))])
        await db.flush()
        db.add_all([ContractDB(world_id="w", federation_id=fed, wrestler_id=wid, start_date="2026-01-01")
                    for wid, fed in (("star", "home"), ("foe", "home"), ("mine", "home"), ("abroad", "away"))])
        db.add_all([
            PlayerDB(user_id=users["promoter"].id, world_id="w", player_type="promoter", federation_id="home"),
            PlayerDB(user_id=users["worker"].id, world_id="w", player_type="wrestler", wrestler_id="mine"),
            PlayerDB(user_id=users["rival"].id, world_id="w", player_type="promoter", federation_id="away"),
        ])
        db.add_all([
            WrestlerIntentDB(id="title", world_id="w", federation_id="home", wrestler_id="star",
                             intent_type="match_request", source="agent", status="pending",
                             created_date="2026-03-30"),
            WrestlerIntentDB(id="feud", world_id="w", federation_id="home", wrestler_id="foe",
                             intent_type="feud_proposal", target_wrestler_id="star", source="agent",
                             status="pending", created_date="2026-03-31"),
            WrestlerIntentDB(id="own", world_id="w", federation_id="home", wrestler_id="mine",
                             intent_type="match_request", source="player", status="granted",
                             created_date="2026-03-29", resolved_date="2026-03-29"),
            WrestlerIntentDB(id="theirs", world_id="w", federation_id="away", wrestler_id="abroad",
                             intent_type="match_request", source="agent", status="pending",
                             created_date="2026-03-31"),
        ])
        for name, user in users.items():
            tokens[name] = {"Authorization": f"Bearer {create_access_token({'sub': user.id})}"}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_promoter_sees_their_locker_room(inbox):
    client, tokens, _ = inbox
    response = client.get("/game/federations/home/intents", headers=tokens["promoter"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pending_count"] == 2
    assert [i["id"] for i in body["intents"]] == ["feud", "title", "own"]
    feud = body["intents"][0]
    assert (feud["wrestler_name"], feud["target_wrestler_name"]) == ("Foe", "Star")

    pending = client.get("/game/federations/home/intents?status=pending", headers=tokens["promoter"])
    assert [i["id"] for i in pending.json()["intents"]] == ["feud", "title"]
    bad = client.get("/game/federations/home/intents?status=maybe", headers=tokens["promoter"])
    assert bad.status_code == 422


def test_locker_room_is_private_to_its_promoter(inbox):
    client, tokens, _ = inbox
    for who in ("rival", "worker", "outsider"):
        assert client.get("/game/federations/home/intents", headers=tokens[who]).status_code == 403
    assert client.get("/game/federations/nowhere/intents", headers=tokens["promoter"]).status_code == 404
    assert client.get("/game/federations/home/intents").status_code == 401


def test_wrestler_sees_own_requests(inbox):
    client, tokens, _ = inbox
    mine = client.get("/game/wrestlers/mine/intents", headers=tokens["worker"])
    assert mine.status_code == 200, mine.text
    assert [(i["id"], i["status"]) for i in mine.json()["intents"]] == [("own", "granted")]
    # Their promoter can look too; other players cannot.
    assert client.get("/game/wrestlers/mine/intents", headers=tokens["promoter"]).status_code == 200
    assert client.get("/game/wrestlers/star/intents", headers=tokens["worker"]).status_code == 403
    assert client.get("/game/wrestlers/mine/intents", headers=tokens["rival"]).status_code == 403
    assert client.get("/game/wrestlers/ghost/intents", headers=tokens["worker"]).status_code == 404


async def test_promoter_denies_and_it_costs_morale(inbox):
    client, tokens, sessions = inbox
    response = client.post("/game/intents/title/resolve", headers=tokens["promoter"],
                           json={"decision": "deny", "note": "Not yet, kid"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "denied"
    assert response.json()["resolution_note"] == "Not yet, kid"
    assert response.json()["resolved_date"] == "2026-04-01"
    async with sessions() as db:
        assert (await db.get(GameWrestlerDB, "star")).morale < 70
        assert (await db.scalar(select(func.count()).select_from(WrestlerHistoryDB).filter_by(wrestler_id="star", event_type="request_denied")) or 0) == 1
    again = client.post("/game/intents/title/resolve", headers=tokens["promoter"], json={"decision": "grant"})
    assert again.status_code == 409


async def test_promoter_grants_a_feud(inbox):
    client, tokens, sessions = inbox
    response = client.post("/game/intents/feud/resolve", headers=tokens["promoter"], json={"decision": "grant"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "fulfilled"
    async with sessions() as db:
        storyline = await db.get(StorylineDB, response.json()["payload"]["storyline_id"])
        assert storyline.federation_id == "home" and storyline.storyline_type == "feud"


async def test_defer_keeps_it_pending(inbox):
    client, tokens, sessions = inbox
    for expected in (1, 2):
        response = client.post("/game/intents/title/resolve", headers=tokens["promoter"],
                               json={"decision": "defer"})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "pending"
        assert response.json()["payload"]["deferred"] == expected
    async with sessions() as db:
        assert (await db.get(GameWrestlerDB, "star")).morale == 70


def test_only_the_federations_promoter_resolves(inbox):
    client, tokens, _ = inbox
    for who in ("rival", "worker", "outsider"):
        response = client.post("/game/intents/title/resolve", headers=tokens[who], json={"decision": "grant"})
        assert response.status_code == 403, who
    assert client.post("/game/intents/theirs/resolve", headers=tokens["promoter"],
                       json={"decision": "grant"}).status_code == 403
    assert client.post("/game/intents/nope/resolve", headers=tokens["promoter"],
                       json={"decision": "grant"}).status_code == 404
    assert client.post("/game/intents/title/resolve", headers=tokens["promoter"],
                       json={"decision": "maybe"}).status_code == 422


@pytest.mark.parametrize("intent_type", ["feud_proposal", "alliance_proposal"])
@pytest.mark.parametrize("settings,server_enabled,spent,expected", [
    pytest.param({"mode": "off"}, True, 0, False, id="world-off"),
    pytest.param({"mode": "full"}, False, 0, False, id="server-off"),
    pytest.param({"mode": "full", "daily_budget_usd": 0}, True, 0, False, id="zero-budget"),
    pytest.param({"mode": "full", "daily_budget_usd": 0.01}, True, 0.01, False, id="spent-budget"),
    pytest.param({"mode": "full", "overrides": {"storyline_booker": False}},
                 True, 0, False, id="disabled-feature"),
    pytest.param({"mode": "key_moments"}, True, 0, True, id="key-moments"),
    pytest.param({"mode": "full"}, True, 0, True, id="full"),
])
async def test_grant_storyline_intent_obeys_world_policy(
    inbox, monkeypatch, fake_llm, intent_type, settings, server_enabled, spent, expected,
):
    from models.core_models import WorldStateDB

    client, tokens, sessions = inbox
    async with sessions.begin() as db:
        llm_policy.set_settings(await db.get(WorldDB, "w"), settings)
        (await db.get(WrestlerIntentDB, "feud")).intent_type = intent_type
        if spent:
            db.add(WorldStateDB(world_id="w", key=llm_policy.USAGE_KEY, value={
                llm_policy._today(): {"calls": 1, "cost_usd": spent,
                                      "by_feature": {"promo": {"calls": 1, "cost_usd": spent}}},
            }))
    monkeypatch.setenv("LLMFED_USE_LLM", "1" if server_enabled else "0")
    fake_llm.cost_per_call = 0.01
    kind = "feud" if intent_type == "feud_proposal" else "alliance"
    fake_llm.queue(f"TYPE: {kind}\nNAME: Terms of Engagement\nDESCRIPTION: Foe and Star settle their future.")
    response = client.post("/game/intents/feud/resolve", headers=tokens["promoter"], json={"decision": "grant"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "fulfilled"
    assert len(fake_llm.calls) == int(expected)
    async with sessions() as db:
        storyline = await db.get(StorylineDB, response.json()["payload"]["storyline_id"])
        assert storyline.storyline_type == kind
        assert (storyline.name == "Terms of Engagement") is expected
        today = (await llm_policy.usage_report(db, await db.get(WorldDB, "w")))["today"]
        assert today["calls"] == int(expected) + int(bool(spent))
        assert today["cost_usd"] == pytest.approx(spent + 0.01 * int(expected))
        assert today["by_feature"].get("storyline_booker", {}).get("calls", 0) == int(expected)
    again = client.post("/game/intents/feud/resolve", headers=tokens["promoter"], json={"decision": "grant"})
    assert again.status_code == 409
    assert len(fake_llm.calls) == int(expected)
    assert llm_policy.current_world_id() is None


async def test_storyline_service_reuses_outer_policy_budget(inbox, monkeypatch, fake_llm):
    from game_service.storyline_service import create_storyline

    _, _, sessions = inbox
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    async with sessions.begin() as db:
        world = await db.get(WorldDB, "w")
        llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 0.01})
        async with llm_policy.world_scope(db, world):
            await create_storyline(db, "w", "home", ["foe", "star"])
            await create_storyline(db, "w", "home", ["foe", "mine"])
            assert llm_policy.current_world_id() == "w"
        assert llm_policy.current_world_id() is None
    assert len(fake_llm.calls) == 1
    async with sessions() as db:
        today = (await llm_policy.usage_report(db, await db.get(WorldDB, "w")))["today"]
        assert today["calls"] == 1
        assert today["by_feature"]["storyline_booker"]["cost_usd"] == 0.01


@pytest.mark.parametrize("target_enabled", [False, True])
async def test_storyline_service_uses_its_own_world_policy(inbox, monkeypatch, fake_llm, target_enabled):
    from game_service.storyline_service import create_storyline

    _, _, sessions = inbox
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    async with sessions.begin() as db:
        target = await db.get(WorldDB, "w")
        other = WorldDB(id="other", name="Another World")
        db.add(other)
        llm_policy.set_settings(target, {"mode": "full" if target_enabled else "off"})
        llm_policy.set_settings(other, {"mode": "off" if target_enabled else "full"})
        async with llm_policy.world_scope(db, other):
            await create_storyline(db, "w", "home", ["foe", "star"])
            assert llm_policy.current_world_id() == "other"
    assert len(fake_llm.calls) == int(target_enabled)
    assert llm_policy.current_world_id() is None
    async with sessions() as db:
        assert (await llm_policy.usage_report(db, await db.get(WorldDB, "w")))["today"]["calls"] == int(target_enabled)
        assert (await llm_policy.usage_report(db, await db.get(WorldDB, "other")))["today"]["calls"] == 0


async def test_storyline_unknown_world_never_calls_provider(inbox, monkeypatch, fake_llm):
    from game_service.storyline_service import create_storyline

    _, _, sessions = inbox
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    async with sessions() as db:
        with pytest.raises(ValueError, match="World not found"):
            await create_storyline(db, "missing", "home", [])
    assert fake_llm.calls == []


async def test_authored_storyline_keeps_its_description_with_ai_on(inbox, monkeypatch, fake_llm):
    from game_service.storyline_service import create_storyline

    _, _, sessions = inbox
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    async with sessions.begin() as db:
        llm_policy.set_settings(await db.get(WorldDB, "w"), {"mode": "full"})
        storyline = await create_storyline(db, "w", "home", ["foe", "star"],
                                     name="Their Story", description="They chose these terms.")
        assert storyline.name == "Their Story"
        assert storyline.description == "They chose these terms."
    assert fake_llm.calls == []
