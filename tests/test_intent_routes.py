"""HTTP tests for the Locker Room inbox and a wrestler's own requests."""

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
    ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, StorylineDB, UserDB, WorldDB,
    WrestlerHistoryDB, WrestlerIntentDB,
)


@pytest_asyncio.fixture
async def inbox(tmp_path, monkeypatch):
    db_path = tmp_path / "inbox.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    tokens = {}
    with sessions.begin() as db:
        users = {name: UserDB(username=name, email=f"{name}@example.test", password_hash="unused")
                 for name in ("promoter", "worker", "rival", "outsider")}
        db.add_all([*users.values(), WorldDB(id="w", name="Inbox", current_game_date="2026-04-01")])
        db.flush()
        db.add_all([
            GameFederationDB(id="home", world_id="w", name="Home", is_npc=False),
            GameFederationDB(id="away", world_id="w", name="Away", is_npc=False),
        ])
        db.add_all([GameWrestlerDB(id=wid, world_id="w", name=name, morale=70)
                    for wid, name in (("star", "Star"), ("foe", "Foe"), ("mine", "Mine"), ("abroad", "Abroad"))])
        db.flush()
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

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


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


def test_promoter_denies_and_it_costs_morale(inbox):
    client, tokens, sessions = inbox
    response = client.post("/game/intents/title/resolve", headers=tokens["promoter"],
                           json={"decision": "deny", "note": "Not yet, kid"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "denied"
    assert response.json()["resolution_note"] == "Not yet, kid"
    assert response.json()["resolved_date"] == "2026-04-01"
    with sessions() as db:
        assert db.get(GameWrestlerDB, "star").morale < 70
        assert db.query(WrestlerHistoryDB).filter_by(wrestler_id="star", event_type="request_denied").count() == 1
    again = client.post("/game/intents/title/resolve", headers=tokens["promoter"], json={"decision": "grant"})
    assert again.status_code == 409


def test_promoter_grants_a_feud(inbox):
    client, tokens, sessions = inbox
    response = client.post("/game/intents/feud/resolve", headers=tokens["promoter"], json={"decision": "grant"})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "fulfilled"
    with sessions() as db:
        storyline = db.get(StorylineDB, response.json()["payload"]["storyline_id"])
        assert storyline.federation_id == "home" and storyline.storyline_type == "feud"


def test_defer_keeps_it_pending(inbox):
    client, tokens, sessions = inbox
    for expected in (1, 2):
        response = client.post("/game/intents/title/resolve", headers=tokens["promoter"],
                               json={"decision": "defer"})
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "pending"
        assert response.json()["payload"]["deferred"] == expected
    with sessions() as db:
        assert db.get(GameWrestlerDB, "star").morale == 70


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
