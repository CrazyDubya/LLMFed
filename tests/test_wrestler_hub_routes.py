"""HTTP tests for the unified Wrestler Career Hub endpoint."""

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
    ChampionshipDB,
    ContractDB,
    GameFederationDB,
    GameNarrativeLogDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    PlayerDB,
    ShowDB,
    ShowSegmentDB,
    StorylineDB,
    StorylineParticipantDB,
    UserDB,
    WorldDB,
)


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token({'sub': user_id})}"}


@pytest_asyncio.fixture
async def hub_client(tmp_path, monkeypatch):
    db_path = tmp_path / "hub.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)

    with sessions.begin() as db:
        db.add_all([
            WorldDB(id="world-1", name="Hub World", current_game_date="2026-04-12", current_tick=10),
            WorldDB(id="world-2", name="Other World", current_game_date="2026-04-12", current_tick=10),
            UserDB(id="owner", username="owner", email="owner@example.test", password_hash="unused"),
            UserDB(id="rival", username="rival", email="rival@example.test", password_hash="unused"),
            UserDB(id="promoter", username="promoter", email="promoter@example.test", password_hash="unused"),
            UserDB(id="free-user", username="free", email="free@example.test", password_hash="unused"),
        ])
        db.flush()

        db.add_all([
            GameFederationDB(id="fed-1", world_id="world-1", name="Ironclad Pro Wrestling", short_name="IPW", prestige=80),
            GameFederationDB(id="fed-2", world_id="world-1", name="Rival Fed", short_name="RF", prestige=60),
        ])
        db.flush()

        db.add_all([
            GameWrestlerDB(id="vance", world_id="world-1", name="Marcus Vance", popularity=68, morale=76),
            GameWrestlerDB(id="graves", world_id="world-1", name="Damian Graves", popularity=70, morale=70),
            GameWrestlerDB(id="mercer", world_id="world-1", name="Cole Mercer", popularity=64, morale=65),
            GameWrestlerDB(id="free-agent", world_id="world-1", name="Lone Wolf", popularity=45, morale=60),
        ])
        db.flush()

        db.add_all([
            PlayerDB(user_id="owner", world_id="world-1", player_type="wrestler", wrestler_id="vance"),
            PlayerDB(user_id="rival", world_id="world-1", player_type="wrestler", wrestler_id="graves"),
            PlayerDB(user_id="promoter", world_id="world-1", player_type="promoter", federation_id="fed-1"),
            PlayerDB(user_id="free-user", world_id="world-1", player_type="wrestler", wrestler_id="free-agent"),
            ContractDB(
                id="contract-1",
                world_id="world-1",
                wrestler_id="vance",
                federation_id="fed-1",
                status="active",
                salary_weekly=4500.0,
                start_date="2026-01-01",
                end_date="2026-12-31",
                is_exclusive=True,
            ),
            ChampionshipDB(
                id="title-ic",
                world_id="world-1",
                federation_id="fed-1",
                name="Ironclad Intercontinental Title",
                prestige=78,
                defenses=3,
                current_holder_id="vance",
            ),
        ])

        # Completed matches for win/loss/draw record: 1 win, 1 loss, 1 draw
        db.add_all([
            MatchDB(id="m-win", world_id="world-1", is_completed=True, winner_id="vance", finish_type="pinfall"),
            MatchDB(id="m-loss", world_id="world-1", is_completed=True, winner_id="graves", finish_type="submission"),
            MatchDB(id="m-draw", world_id="world-1", is_completed=True, winner_id=None, finish_type="time_limit_draw"),
        ])
        db.flush()
        db.add_all([
            MatchParticipantDB(match_id="m-win", wrestler_id="vance", role="competitor", is_winner=True),
            MatchParticipantDB(match_id="m-win", wrestler_id="mercer", role="competitor"),
            MatchParticipantDB(match_id="m-loss", wrestler_id="vance", role="competitor"),
            MatchParticipantDB(match_id="m-loss", wrestler_id="graves", role="competitor", is_winner=True),
            MatchParticipantDB(match_id="m-draw", wrestler_id="vance", role="competitor"),
            MatchParticipantDB(match_id="m-draw", wrestler_id="mercer", role="competitor"),
        ])

        # Active and resolved storylines
        db.add_all([
            StorylineDB(id="sl-1", world_id="world-1", federation_id="fed-1", name="Blood Feud", status="active", heat=74),
            StorylineDB(id="sl-2", world_id="world-1", federation_id="fed-1", name="Title Contender Race", status="climax", heat=52),
            StorylineDB(id="sl-old", world_id="world-1", federation_id="fed-1", name="Old Beef", status="resolved", heat=90),
        ])
        db.flush()
        db.add_all([
            StorylineParticipantDB(storyline_id="sl-1", wrestler_id="vance", role="protagonist"),
            StorylineParticipantDB(storyline_id="sl-1", wrestler_id="graves", role="antagonist"),
            StorylineParticipantDB(storyline_id="sl-2", wrestler_id="vance", role="protagonist"),
            StorylineParticipantDB(storyline_id="sl-2", wrestler_id="mercer", role="antagonist"),
            StorylineParticipantDB(storyline_id="sl-old", wrestler_id="vance", role="protagonist"),
            StorylineParticipantDB(storyline_id="sl-old", wrestler_id="graves", role="antagonist"),
        ])

        # Shows: 1 past, 1 completed, 1 canceled, 1 other fed, and 6 upcoming for fed-1 (should cap at 5)
        db.add_all([
            ShowDB(id="sh-past", world_id="world-1", federation_id="fed-1", name="Past Show", show_type="weekly", game_date="2026-04-05"),
            ShowDB(id="sh-done", world_id="world-1", federation_id="fed-1", name="Done Show", show_type="weekly", game_date="2026-04-14", is_completed=True),
            ShowDB(id="sh-cancel", world_id="world-1", federation_id="fed-1", name="Canceled Show", show_type="weekly", game_date="2026-04-15", is_canceled=True),
            ShowDB(id="sh-other", world_id="world-1", federation_id="fed-2", name="Other Fed Show", show_type="weekly", game_date="2026-04-16"),
            ShowDB(id="sh-1", world_id="world-1", federation_id="fed-1", name="Friday Night Fury", show_type="weekly", game_date="2026-04-17"),
            ShowDB(id="sh-2", world_id="world-1", federation_id="fed-1", name="Midweek Mayhem", show_type="house_show", game_date="2026-04-21"),
            ShowDB(id="sh-3", world_id="world-1", federation_id="fed-1", name="Spring Reckoning", show_type="ppv", game_date="2026-04-26"),
            ShowDB(id="sh-4", world_id="world-1", federation_id="fed-1", name="May Madness 1", show_type="weekly", game_date="2026-05-01"),
            ShowDB(id="sh-5", world_id="world-1", federation_id="fed-1", name="May Madness 2", show_type="weekly", game_date="2026-05-08"),
            ShowDB(id="sh-6", world_id="world-1", federation_id="fed-1", name="May Madness 3", show_type="weekly", game_date="2026-05-15"),
        ])
        db.flush()

        # Book Vance on sh-3 (Spring Reckoning) vs Damian Graves
        db.add(MatchDB(id="m-upcoming", world_id="world-1", is_completed=False))
        db.flush()
        db.add_all([
            ShowSegmentDB(id="seg-1", show_id="sh-3", position=1, segment_type="match", match_id="m-upcoming"),
            MatchParticipantDB(match_id="m-upcoming", wrestler_id="vance", role="competitor"),
            MatchParticipantDB(match_id="m-upcoming", wrestler_id="graves", role="competitor"),
        ])

        # Promo narrative events: 2 for Vance, 1 for someone else, 1 non-promo for Vance
        db.add_all([
            GameNarrativeLogDB(
                world_id="world-1", game_date="2026-04-08", tick=6, event_type="promo",
                description="Marcus Vance cuts a promo (quality: 74, pop +3)",
                involved_entities=["vance"],
            ),
            GameNarrativeLogDB(
                world_id="world-1", game_date="2026-04-09", tick=7, event_type="promo",
                description="Cole Mercer cuts a promo (quality: 60, pop +2)",
                involved_entities=["mercer"],
            ),
            GameNarrativeLogDB(
                world_id="world-1", game_date="2026-04-10", tick=8, event_type="match",
                description="Marcus Vance defeated Cole Mercer",
                involved_entities=["vance", "mercer"],
            ),
            GameNarrativeLogDB(
                world_id="world-1", game_date="2026-04-11", tick=9, event_type="promo",
                description="Marcus Vance cuts a promo (quality: 82, pop +4)",
                involved_entities=["vance", "graves"],
            ),
        ])

    def override_sync_db():
        with sessions() as db:
            yield db

    async def override_auth_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_sync_db)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_auth_db)
    try:
        with TestClient(app, base_url="http://localhost", headers=_auth("owner")) as client:
            yield client
    finally:
        engine.dispose()
        await auth_engine.dispose()


def test_career_hub_enforces_wrestler_ownership(hub_client):
    assert hub_client.get("/game/worlds/world-1/wrestlers/vance/hub").status_code == 200
    assert hub_client.get("/game/worlds/world-1/wrestlers/vance/hub", headers=_auth("rival")).status_code == 404
    assert hub_client.get("/game/worlds/world-1/wrestlers/vance/hub", headers=_auth("promoter")).status_code == 404
    assert hub_client.get("/game/worlds/world-2/wrestlers/vance/hub").status_code == 404
    assert hub_client.get("/game/worlds/world-1/wrestlers/missing/hub").status_code == 404


def test_career_hub_returns_full_dossier_schedule_and_promos(hub_client):
    response = hub_client.get("/game/worlds/world-1/wrestlers/vance/hub")
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["wrestler_id"] == "vance"
    assert data["federation"] == {
        "id": "fed-1",
        "name": "Ironclad Pro Wrestling",
        "short_name": "IPW",
        "prestige": 80,
    }
    assert data["contract"] == {
        "id": "contract-1",
        "status": "active",
        "salary_weekly": 4500.0,
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
        "is_exclusive": True,
    }
    assert data["championships"] == [
        {
            "id": "title-ic",
            "name": "Ironclad Intercontinental Title",
            "prestige": 78,
            "defenses": 3,
        }
    ]
    assert data["win_loss"] == {"wins": 1, "losses": 1, "draws": 1}

    assert [s["name"] for s in data["active_storylines"]] == ["Blood Feud", "Title Contender Race"]
    assert data["active_storylines"][0]["heat"] == 74
    assert data["active_storylines"][0]["rivals"] == [{"id": "graves", "name": "Damian Graves"}]
    assert data["active_storylines"][1]["rivals"] == [{"id": "mercer", "name": "Cole Mercer"}]

    # Capped at 5 upcoming non-completed, non-canceled federation shows in ascending date order
    shows = data["upcoming_shows"]
    assert len(shows) == 5
    assert [s["id"] for s in shows] == ["sh-1", "sh-2", "sh-3", "sh-4", "sh-5"]
    assert [s["is_booked"] for s in shows] == [False, False, True, False, False]
    assert shows[2]["match_id"] == "m-upcoming"
    assert shows[2]["opponents"] == ["Damian Graves"]

    # Recent promos filtered to Vance, newest first
    promos = data["recent_promos"]
    assert len(promos) == 2
    assert promos[0]["game_date"] == "2026-04-11"
    assert "quality: 82" in promos[0]["description"]
    assert promos[1]["game_date"] == "2026-04-08"


def test_career_hub_handles_free_agent(hub_client):
    response = hub_client.get("/game/worlds/world-1/wrestlers/free-agent/hub", headers=_auth("free-user"))
    assert response.status_code == 200, response.text
    data = response.json()

    assert data["wrestler_id"] == "free-agent"
    assert data["federation"] is None
    assert data["contract"] is None
    assert data["championships"] == []
    assert data["active_storylines"] == []
    assert data["upcoming_shows"] == []
    assert data["recent_promos"] == []
