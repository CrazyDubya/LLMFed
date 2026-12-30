"""HTTP and prompt-integration tests for inline wrestler persona, memory, and commentary booth editors."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import commentary_service
from game_service.character_prompts import build_character_system_prompt
from models.db_models import Base
from models.game_models import (
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    PlayerDB,
    WorldDB,
)
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR, WrestlerMemoryDB


@pytest.fixture
def creative_env(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    with sessions.begin() as db:
        db.add(WorldDB(id="world-1", name="Apex World", current_game_date="2026-05-01"))
        db.add(GameFederationDB(id="fed-1", world_id="world-1", name="Apex Wrestling", is_npc=False))
        db.add(GameFederationDB(id="fed-2", world_id="world-1", name="Rival Wrestling", is_npc=False))
        db.add(GameWrestlerDB(
            id="w-1", world_id="world-1", name="Jackson Vane", alignment="heel", is_npc=False,
        ))
        db.add(GameWrestlerDB(
            id="w-2", world_id="world-1", name="Dante Cross", alignment="face", is_npc=True,
        ))
        db.add(ContractDB(
            id="c-1", world_id="world-1", wrestler_id="w-1", federation_id="fed-1",
            status="active", start_date="2026-01-01",
        ))
        db.add(ContractDB(
            id="c-2", world_id="world-1", wrestler_id="w-2", federation_id="fed-2",
            status="active", start_date="2026-01-01",
        ))
        db.add(PlayerDB(
            id="p-promoter-1", user_id="promoter-1", world_id="world-1",
            player_type="promoter", federation_id="fed-1", is_active=True,
        ))
        db.add(PlayerDB(
            id="p-promoter-2", user_id="promoter-2", world_id="world-1",
            player_type="promoter", federation_id="fed-2", is_active=True,
        ))
        db.add(PlayerDB(
            id="p-wrestler-1", user_id="wrestler-1", world_id="world-1",
            player_type="wrestler", wrestler_id="w-1", is_active=True,
        ))
        db.add(WrestlerMemoryDB(
            id="mem-month-1",
            world_id="world-1",
            wrestler_id="w-1",
            tier=MEMORY_TIER_MONTH,
            period_start="2026-04-01",
            period_end="2026-04-30",
            summary="In April 2026 you went 3-0 in 3 matches.",
            source="template",
            created_date="2026-05-01",
        ))
        db.add(WrestlerMemoryDB(
            id="mem-year-1",
            world_id="world-1",
            wrestler_id="w-1",
            tier=MEMORY_TIER_YEAR,
            period_start="2025-01-01",
            period_end="2025-12-31",
            summary="Captured the Apex Heavyweight Championship.",
            source="llm",
            created_date="2026-01-01",
        ))

    current_user = {"token": TokenData(user_id="wrestler-1", role="player")}

    def get_db():
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: current_user["token"])
    try:
        with TestClient(app, base_url="http://localhost") as client:
            yield client, sessions, current_user
    finally:
        engine.dispose()


def test_wrestler_persona_edit_persists_and_shapes_character_prompt(creative_env):
    client, sessions, _ = creative_env
    res = client.put("/game/wrestlers/w-1/persona", json={
        "voice_style": {
            "vocabulary": "street",
            "cadence": "rapid_fire",
            "promo_tempo": "aggressive",
            "speech_patterns": ["yelling", "short_sentences"],
            "catchphrases": ["No mercy in the main event"],
        },
        "backstory": {
            "wrestling_motivation": "legacy",
            "pre_wrestling_career": "Dockyard bouncer",
            "origin_story": "Fought out of the waterfront gyms.",
        },
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["voice_style"]["vocabulary"] == "street"
    assert body["voice_style"]["cadence"] == "rapid_fire"
    assert body["voice_style"]["catchphrases"] == ["No mercy in the main event"]
    assert body["backstory"]["pre_wrestling_career"] == "Dockyard bouncer"

    # Reload via GET
    reload_res = client.get("/game/wrestlers/w-1/persona")
    assert reload_res.status_code == 200
    assert reload_res.json()["voice_style"]["promo_tempo"] == "aggressive"
    assert reload_res.json()["backstory"]["wrestling_motivation"] == "legacy"

    # Verify build_character_system_prompt reflects edited fields
    with sessions() as db:
        prompt = build_character_system_prompt(db, "w-1")
    assert "Your vocabulary is street." in prompt
    assert "Your speaking cadence is rapid_fire." in prompt
    assert "No mercy in the main event" in prompt
    assert "yelling" in prompt
    assert "You got into wrestling because of: legacy." in prompt
    assert "Before wrestling, you were a Dockyard bouncer." in prompt


def test_persona_validation_and_role_permissions(creative_env):
    client, _, current_user = creative_env

    # Invalid enum value rejected
    bad_vocab = client.put("/game/wrestlers/w-1/persona", json={
        "voice_style": {"vocabulary": "pirate_slang"},
    })
    assert bad_vocab.status_code == 422

    # Too-long pre_wrestling_career rejected
    bad_len = client.put("/game/wrestlers/w-1/persona", json={
        "backstory": {"pre_wrestling_career": "x" * 101},
    })
    assert bad_len.status_code == 422

    # Wrestler cannot edit another wrestler
    assert client.put("/game/wrestlers/w-2/persona", json={
        "voice_style": {"vocabulary": "simple"},
    }).status_code == 403

    # Promoter 1 can edit w-1 (in fed-1) but not w-2 (in fed-2)
    current_user["token"] = TokenData(user_id="promoter-1", role="player")
    assert client.put("/game/wrestlers/w-1/persona", json={
        "voice_style": {"vocabulary": "academic"},
    }).status_code == 200
    assert client.put("/game/wrestlers/w-2/persona", json={
        "voice_style": {"vocabulary": "academic"},
    }).status_code == 403


def test_career_memory_patch_marks_player_edited_and_updates_prompt(creative_env):
    client, sessions, current_user = creative_env
    new_summary = "Defended the belt in a brutal steel cage rematch against Dante Cross."
    res = client.patch("/game/wrestlers/w-1/career/memories/mem-month-1", json={
        "summary": new_summary,
    })
    assert res.status_code == 200, res.text
    assert res.json()["summary"] == new_summary
    assert res.json()["source"] == "player"

    # Career endpoint returns player source
    career_res = client.get("/game/wrestlers/w-1/career")
    assert career_res.status_code == 200
    assert career_res.json()["months"][0]["source"] == "player"
    assert career_res.json()["months"][0]["summary"] == new_summary

    # Prompt includes edited memory
    with sessions() as db:
        prompt = build_character_system_prompt(db, "w-1")
    assert new_summary in prompt

    # Empty or overly long summaries rejected
    assert client.patch("/game/wrestlers/w-1/career/memories/mem-month-1", json={"summary": "   "}).status_code == 422
    assert client.patch("/game/wrestlers/w-1/career/memories/mem-month-1", json={"summary": "a" * 421}).status_code == 422

    # Rival promoter cannot edit w-1's memory
    current_user["token"] = TokenData(user_id="promoter-2", role="player")
    assert client.patch("/game/wrestlers/w-1/career/memories/mem-month-1", json={"summary": "hacked"}).status_code == 403


def test_commentary_team_customization_and_permissions(creative_env):
    client, sessions, current_user = creative_env

    # Wrestler can read commentary team but cannot edit it
    get_res = client.get("/game/federations/fed-1/commentary-team")
    assert get_res.status_code == 200
    assert "pbp" in get_res.json()["team"]

    payload = {
        "pbp": {"name": "Vance Mercer", "style": "old-school"},
        "color": {"name": "Bobby Briggs", "style": "bombastic", "lean": "heel"},
    }
    assert client.put("/game/federations/fed-1/commentary-team", json=payload).status_code == 403

    # Rival promoter cannot edit fed-1's commentary team
    current_user["token"] = TokenData(user_id="promoter-2", role="player")
    assert client.put("/game/federations/fed-1/commentary-team", json=payload).status_code == 403

    # Owning promoter can update it
    current_user["token"] = TokenData(user_id="promoter-1", role="player")
    put_res = client.put("/game/federations/fed-1/commentary-team", json=payload)
    assert put_res.status_code == 200, put_res.text
    assert put_res.json()["team"] == payload

    # Invalid style or lean rejected
    bad_payload = {
        "pbp": {"name": "Vance Mercer", "style": "chaotic"},
        "color": {"name": "Bobby Briggs", "style": "bombastic", "lean": "heel"},
    }
    assert client.put("/game/federations/fed-1/commentary-team", json=bad_payload).status_code == 422

    # Subsequent commentary generation uses updated booth
    with sessions() as db:
        fed = db.get(GameFederationDB, "fed-1")
        team = commentary_service.team_for_federation(fed)
    assert team["pbp"]["name"] == "Vance Mercer"
    assert team["pbp"]["style"] == "old-school"
    assert team["color"]["name"] == "Bobby Briggs"
    assert team["color"]["lean"] == "heel"
