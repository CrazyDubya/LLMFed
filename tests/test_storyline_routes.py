"""HTTP regression tests for storyline routes."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from models.core_models import WorldSpectatorDB
from models.db_models import Base
from models.game_models import (
    WorldDB, GameWrestlerDB, StorylineDB, StorylineParticipantDB, PlayerDB, GameNarrativeLogDB,
    ContractDB, GameFederationDB, PlayerActionDB,
)


@pytest.fixture
def storyline_api():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions() as db:
        db.add(WorldDB(id="story-world", name="Story World"))
        db.add(GameWrestlerDB(id="hero", world_id="story-world", name="The Hero"))
        db.add(GameWrestlerDB(id="villain", world_id="story-world", name="The Villain"))
        db.add(PlayerDB(id="story-player", user_id="story-user", world_id="story-world",
                        player_type="wrestler", wrestler_id="hero"))
        db.commit()

    def get_db():
        with sessions() as db:
            yield db

    overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db_sync] = get_db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id="story-user")
    try:
        yield TestClient(app, base_url="http://localhost", raise_server_exceptions=False), sessions, engine
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(overrides)
        engine.dispose()


@pytest.mark.parametrize("count,with_participants", [(0, False), (1, False), (5, False), (1, True), (5, True)])
def test_list_storylines_batches_participants(storyline_api, count, with_participants):
    client, sessions, engine = storyline_api
    with sessions() as db:
        for index in range(count):
            storyline_id = f"story-{index}"
            db.add(StorylineDB(id=storyline_id, world_id="story-world", name=f"Story {index}", heat=60 + index))
            if with_participants:
                db.add(StorylineParticipantDB(
                    storyline_id=storyline_id, wrestler_id="hero", role="protagonist",
                ))
        db.commit()

    selects = []

    def count_selects(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine, "before_cursor_execute", count_selects)
    try:
        response = client.get("/game/worlds/story-world/storylines")
    finally:
        event.remove(engine, "before_cursor_execute", count_selects)
    print(f"storylines={count} participants={with_participants} SELECTs={len(selects)}")
    print(f"HTTP {response.status_code} {response.text}")
    assert response.status_code == 200, response.text
    body = response.json()
    assert [story["name"] for story in body] == [f"Story {index}" for index in reversed(range(count))]
    for story in body:
        assert story["participants"] == ([{
            "wrestler_id": "hero", "wrestler_name": "The Hero", "role": "protagonist",
        }] if with_participants else [])
    assert len(selects) == (1 if not count else 3 if with_participants else 2)


def test_list_storylines_invalid_limit(storyline_api):
    client, _, _ = storyline_api
    response = client.get("/game/worlds/story-world/storylines?limit=0")
    assert response.status_code == 422


def test_list_storylines_filters_by_federation_before_limiting(storyline_api):
    client, sessions, _ = storyline_api
    with sessions.begin() as db:
        db.add_all([
            StorylineDB(id="own", world_id="story-world", federation_id="home-fed",
                        name="Home Rivalry", status="active", heat=40),
            StorylineDB(id="resolved", world_id="story-world", federation_id="home-fed",
                        name="Old Rivalry", status="resolved", heat=60),
            StorylineDB(id="rival", world_id="story-world", federation_id="rival-fed",
                        name="Rival Federation Feud", status="active", heat=80),
            StorylineDB(id="unaffiliated", world_id="story-world",
                        name="Unaffiliated Feud", status="active", heat=90),
        ])

    response = client.get("/game/worlds/story-world/storylines", params={
        "federation_id": "home-fed", "status": "active", "limit": 1,
    })
    assert response.status_code == 200, response.text
    assert [story["id"] for story in response.json()] == ["own"]


def test_create_storyline_missing_world(storyline_api):
    client, _, _ = storyline_api
    response = client.post("/game/worlds/missing-world/storylines", json={
        "name": "Missing World Story", "wrestler_ids": ["hero", "villain"],
    })
    assert response.status_code == 404, response.text
    assert response.json()["message"] == "World not found"


def test_create_storyline_rejects_wrestler_from_another_world(promoter_storyline_api):
    client, sessions = promoter_storyline_api
    with sessions.begin() as db:
        db.add(WorldDB(id="other-world", name="Other World"))
        db.add(WorldSpectatorDB(world_id="other-world", user_id="story-user"))
        db.add(GameWrestlerDB(id="visitor", world_id="other-world", name="The Visitor"))

    response = client.post("/game/worlds/story-world/storylines", json={
        "name": "Cross-world feud", "description": "A rivalry", "wrestler_ids": ["hero", "villain", "visitor"],
    })
    detail = client.get("/game/wrestlers/visitor")
    assert detail.status_code == 200, detail.text
    print(f"POST HTTP {response.status_code} {response.text}")
    print(f"GET HTTP {detail.status_code} active_storylines={detail.json()['active_storylines']}")
    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Wrestler not found in this world"
    assert detail.json()["active_storylines"] == []
    with sessions() as db:
        assert db.query(StorylineDB).count() == 0


def test_create_storyline_returns_saved_body(promoter_storyline_api):
    client, sessions = promoter_storyline_api
    response = client.post("/game/worlds/story-world/storylines", json={
        "name": "Bad Blood", "description": "A rivalry", "wrestler_ids": ["hero", "villain"],
    })
    with sessions() as db:
        saved = db.query(StorylineDB).one()
        saved_id = saved.id
        assert saved.name == "Bad Blood"
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["id"] == saved_id
    assert body["name"] == "Bad Blood"
    assert body["status"] == "brewing"
    assert body["participants"] == [
        {"wrestler_id": "hero", "wrestler_name": "The Hero", "role": "protagonist"},
        {"wrestler_id": "villain", "wrestler_name": "The Villain", "role": "antagonist"},
    ]


@pytest.fixture
def promoter_storyline_api(storyline_api):
    client, sessions, _ = storyline_api
    with sessions.begin() as db:
        db.add(GameFederationDB(id="story-fed", world_id="story-world", name="Story Fed", is_npc=False))
        player = db.get(PlayerDB, "story-player")
        player.player_type = "promoter"
        player.wrestler_id = None
        player.federation_id = "story-fed"
        for wrestler_id in ("hero", "villain"):
            db.add(ContractDB(world_id="story-world", federation_id="story-fed",
                              wrestler_id=wrestler_id, start_date="2026-01-01", status="active"))
    return client, sessions


@pytest.mark.parametrize("queued", [False, True], ids=["direct", "queued"])
def test_create_storyline_rejects_duplicate_wrestlers(promoter_storyline_api, queued):
    client, sessions = promoter_storyline_api
    data = {"wrestler_ids": ["hero", "hero"], "federation_id": "story-fed", "storyline_type": "feud"}
    path = "/game/worlds/story-world"
    if queued:
        response = client.post(f"{path}/actions", json={"action_type": "create_storyline", "action_data": data})
    else:
        response = client.post(f"{path}/storylines", json=data)

    assert response.status_code == 400, response.text
    assert response.json()["message"] == "Storyline wrestler IDs must be unique"
    with sessions() as db:
        assert db.query(PlayerActionDB).count() == 0
        assert db.query(StorylineDB).count() == 0
        assert db.query(StorylineParticipantDB).count() == 0


def test_promoter_creates_storyline_with_distinct_wrestlers(promoter_storyline_api):
    client, sessions = promoter_storyline_api
    response = client.post("/game/worlds/story-world/storylines", json={
        "wrestler_ids": ["villain", "hero"], "federation_id": "story-fed", "storyline_type": "feud",
    })
    assert response.status_code == 201, response.text
    expected = [("villain", "protagonist"), ("hero", "antagonist")]
    assert [(row["wrestler_id"], row["role"]) for row in response.json()["participants"]] == expected
    with sessions() as db:
        assert db.query(StorylineDB).count() == 1
        assert {(row.wrestler_id, row.role) for row in db.query(StorylineParticipantDB)} == set(expected)


@pytest.mark.parametrize("with_participants", [False, True])
def test_update_storyline_returns_saved_status(promoter_storyline_api, with_participants):
    client, sessions = promoter_storyline_api
    with sessions() as db:
        db.add(StorylineDB(
            id="story", world_id="story-world", federation_id="story-fed", name="Bad Blood",
        ))
        if with_participants:
            db.add(StorylineParticipantDB(storyline_id="story", wrestler_id="hero", role="protagonist"))
        db.commit()
    response = client.patch("/game/storylines/story", json={"status": "climax"})
    with sessions() as db:
        assert db.get(StorylineDB, "story").status == "climax"
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "climax"
    assert response.json()["participants"] == ([{
        "wrestler_id": "hero", "wrestler_name": "The Hero", "role": "protagonist",
    }] if with_participants else [])


@pytest.mark.parametrize("live_status", ["brewing", "active", "climax"])
def test_wrestler_active_storylines_excludes_resolved_feud(promoter_storyline_api, live_status):
    client, sessions = promoter_storyline_api
    wrestler_ids = ["hero", "villain"]
    created = client.post("/game/worlds/story-world/storylines", json={
        "name": "Bad Blood", "wrestler_ids": wrestler_ids,
    })
    assert created.status_code == 201, created.text
    storyline_id = created.json()["id"]
    if live_status != "brewing":
        updated = client.patch(f"/game/storylines/{storyline_id}", json={"status": live_status})
        assert updated.status_code == 200, updated.text
        assert updated.json()["status"] == live_status

    for wrestler_id in wrestler_ids:
        detail = client.get(f"/game/wrestlers/{wrestler_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["active_storylines"] == [storyline_id]

    resolved = client.patch(f"/game/storylines/{storyline_id}", json={"status": "resolved"})
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"
    with sessions() as db:
        participants = db.query(StorylineParticipantDB).filter_by(storyline_id=storyline_id).all()
        assert {(row.wrestler_id, row.left_date) for row in participants} == {
            ("hero", None), ("villain", None),
        }

    for wrestler_id in wrestler_ids:
        detail = client.get(f"/game/wrestlers/{wrestler_id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["active_storylines"] == []


def test_update_storyline_missing(storyline_api):
    client, _, _ = storyline_api
    response = client.patch("/game/storylines/missing", json={"status": "climax"})
    assert response.status_code == 404
    assert response.json()["message"] == "Storyline not found"


def test_wrestler_active_storylines_excludes_abandoned_and_left_storylines(storyline_api):
    client, sessions, _ = storyline_api
    with sessions.begin() as db:
        db.add_all([
            StorylineDB(id="abandoned", world_id="story-world", name="Abandoned", status="abandoned"),
            StorylineDB(id="left", world_id="story-world", name="Departed", status="active"),
            StorylineParticipantDB(storyline_id="abandoned", wrestler_id="hero"),
            StorylineParticipantDB(storyline_id="left", wrestler_id="hero", left_date="2026-03-14"),
        ])

    detail = client.get("/game/wrestlers/hero")
    assert detail.status_code == 200, detail.text
    assert detail.json()["active_storylines"] == []


def test_promo_storyline_news_carries_world_date_and_tick(storyline_api):
    client, sessions, _ = storyline_api
    with sessions() as db:
        world = db.get(WorldDB, "story-world")
        world.current_game_date = "2026-03-14"
        world.current_tick = 72
        db.add(StorylineDB(id="rivalry", world_id="story-world", name="Rivalry", heat=40))
        db.add_all([
            StorylineParticipantDB(storyline_id="rivalry", wrestler_id="hero", role="protagonist"),
            StorylineParticipantDB(storyline_id="rivalry", wrestler_id="villain", role="antagonist"),
        ])
        db.commit()

    action = client.post("/game/worlds/story-world/actions", json={
        "action_type": "cut_promo",
        "action_data": {"wrestler_id": "hero", "target_wrestler_id": "villain"},
    })
    assert action.status_code == 202, action.text
    tick = client.post("/game/worlds/story-world/tick")
    assert tick.status_code == 200, tick.text
    assert tick.json()["current_game_date"] == "2026-03-15"

    narrative = client.get("/game/worlds/story-world/narrative?limit=500")
    assert narrative.status_code == 200, narrative.text
    storyline_rows = [row for row in narrative.json() if row["event_type"] == "storyline"]
    print(f"HTTP {narrative.status_code} storyline rows: {storyline_rows}")
    assert [row["game_date"] for row in storyline_rows] == ["2026-03-15"]
    with sessions() as db:
        log = db.query(GameNarrativeLogDB).filter_by(event_type="storyline").one()
        assert log.tick == 73
