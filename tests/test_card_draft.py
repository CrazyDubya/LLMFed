"""Draft my card: a whole card proposed without booking, then booked on the promoter's word."""

import random

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import card_draft_service, llm_policy
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, ShowDB, ShowSegmentDB,
    StorylineDB, StorylineParticipantDB, UserDB, WorldDB, WrestlerIntentDB, WrestlerStatsDB,
)

TODAY = "2026-04-01"
NAMES = ["Ace", "Blaze", "Cobra", "Dash", "Echo", "Flint", "Gale", "Hawk"]


def _seed(db):
    db.add(WorldDB(id="w", name="Draft World", current_game_date=TODAY))
    db.add(GameFederationDB(id="home", world_id="w", name="Home Wrestling", short_name="HOME", is_npc=False))
    db.add(GameFederationDB(id="away", world_id="w", name="Away", short_name="AWAY", is_npc=False))
    db.add(UserDB(id="u-p", username="p", email="p@example.test", password_hash="x"))
    db.add(UserDB(id="u-rival", username="rival", email="rival@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-p", world_id="w", player_type="promoter", federation_id="home"))
    db.add(PlayerDB(user_id="u-rival", world_id="w", player_type="promoter", federation_id="away"))
    for i, name in enumerate(NAMES):
        wid = name.lower()
        db.add(GameWrestlerDB(id=wid, world_id="w", name=name, popularity=80 - i * 5, condition=90,
                              is_injured=(wid == "hawk")))
        db.flush()
        db.add(WrestlerStatsDB(wrestler_id=wid))
        db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id="home", wrestler_id=wid,
                          salary_weekly=2000, start_date="2026-01-01", end_date="2027-01-01"))
    db.add(ChampionshipDB(id="belt", world_id="w", federation_id="home", name="Home Title", current_holder_id="ace"))
    db.add(StorylineDB(id="sl", world_id="w", federation_id="home", name="Blaze vs Cobra", status="active", heat=80))
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id="sl", wrestler_id="blaze"),
                StorylineParticipantDB(storyline_id="sl", wrestler_id="cobra")])
    db.add(WrestlerIntentDB(id="req", world_id="w", federation_id="home", wrestler_id="dash",
                            intent_type="match_request", target_wrestler_id="echo", source="agent",
                            status="granted", created_date="2026-03-28", resolved_date="2026-03-29"))
    db.add(ShowDB(id="show", world_id="w", federation_id="home", name="Home Weekly", game_date=TODAY))
    db.add(ShowDB(id="done", world_id="w", federation_id="home", name="Old Show", game_date="2026-03-01",
                  is_completed=True))
    db.flush()


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'draft.db'}")
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine)
    with maker.begin() as db:
        _seed(db)
    yield maker
    engine.dispose()


@pytest_asyncio.fixture
async def client(sessions, tmp_path, monkeypatch):
    async_engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'draft.db'}")
    async_sessions = async_sessionmaker(bind=async_engine)

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)

    def as_user(user_id):
        token = create_access_token({"sub": user_id})
        return TestClient(app, base_url="http://localhost", headers={"Authorization": f"Bearer {token}"},
                          raise_server_exceptions=False)

    yield as_user
    await async_engine.dispose()


def _segment_count(sessions, show_id="show"):
    with sessions() as db:
        return db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show_id).count()


def _draft(sessions):
    with sessions() as db:
        return card_draft_service.draft(db, db.get(ShowDB, "show"))


def test_a_draft_fills_the_card_and_books_nothing(sessions):
    random.seed(7)
    before = random.getstate()
    result = _draft(sessions)

    assert random.getstate() == before
    matches = [s for s in result["segments"] if s["kind"] == "match"]
    assert len(matches) >= 3
    on_card = {p["id"] for m in matches for p in m["participants"]}
    assert "hawk" not in on_card
    assert result["left_out"] == [{"id": "hawk", "name": "Hawk", "why": "Injured"}]
    assert all(s["reason"] for s in result["segments"])
    assert _segment_count(sessions) == 0
    with sessions() as db:
        assert db.get(WrestlerIntentDB, "req").status == "granted"


def test_the_same_world_drafts_the_same_card_twice(sessions):
    random.seed(3)
    first = _draft(sessions)
    random.seed(3)
    second = _draft(sessions)
    assert first == second


def test_reasons_name_the_feud_the_request_and_the_title(sessions):
    result = _draft(sessions)
    reasons = {frozenset(p["id"] for p in s["participants"]): s for s in result["segments"] if s["kind"] == "match"}

    feud = reasons[frozenset({"blaze", "cobra"})]
    assert feud["reason"].startswith("Feud: Blaze vs Cobra")
    request = reasons[frozenset({"dash", "echo"})]
    assert request["reason"] == "Dash asked for this match and you granted it."
    assert request["request_id"] == "req"
    titles = [s for s in result["segments"] if s.get("is_title_match")]
    for t in titles:
        assert "Home Title" in t["reason"] or t["reason"].startswith("Feud") or "asked" in t["reason"]


def test_a_draft_never_calls_the_model(sessions, monkeypatch):
    monkeypatch.setattr(llm_policy, "env_enabled", lambda: True)
    calls = []
    import game_service.character_agent as agent
    monkeypatch.setattr(agent, "booker_decide_finish", lambda *a, **k: calls.append(a) or {})
    _draft(sessions)
    assert calls == []
    with llm_policy.offline():
        assert not llm_policy.allowed("match_finish")
    assert llm_policy.allowed("match_finish")


def test_booking_a_draft_books_it_and_fulfils_the_request(sessions, client):
    api = client("u-p")
    draft = api.post("/game/shows/show/card-draft")
    assert draft.status_code == 200, draft.text
    segments = draft.json()["segments"]

    booked = api.post("/game/shows/show/card-draft/book", json={"segments": [_as_booking(s) for s in segments]})
    assert booked.status_code == 200, booked.text
    assert len(booked.json()["segments"]) == len(segments)
    with sessions() as db:
        intent = db.get(WrestlerIntentDB, "req")
        assert intent.status == "fulfilled"
        assert intent.payload["show_id"] == "show"


def card_draft_service_fields():
    return {"kind", "participant_ids", "match_type", "stipulation", "is_title_match", "championship_id",
            "planned_winner_id", "planned_finish", "request_id", "wrestler_id"}


def _as_booking(segment):
    out = {k: v for k, v in segment.items() if k in card_draft_service_fields()}
    if segment["kind"] == "match":
        out["participant_ids"] = [p["id"] for p in segment["participants"]]
    return out


def test_a_promoter_can_drop_rows_before_booking(sessions, client):
    api = client("u-p")
    segments = api.post("/game/shows/show/card-draft").json()["segments"]
    keep = [s for s in segments if s.get("request_id") != "req"]

    booked = api.post("/game/shows/show/card-draft/book", json={"segments": [_as_booking(s) for s in keep]})
    assert booked.status_code == 200, booked.text
    assert len(booked.json()["segments"]) == len(keep)
    with sessions() as db:
        assert db.get(WrestlerIntentDB, "req").status == "granted"


def test_a_bad_row_books_nothing(sessions, client):
    api = client("u-p")
    segments = [_as_booking(s) for s in api.post("/game/shows/show/card-draft").json()["segments"]]
    segments.append({"kind": "match", "participant_ids": ["ace", "nobody"], "match_type": "singles"})

    booked = api.post("/game/shows/show/card-draft/book", json={"segments": segments})
    assert booked.status_code == 409
    assert _segment_count(sessions) == 0


def test_only_an_empty_open_card_can_be_drafted(sessions, client):
    api = client("u-p")
    segments = [_as_booking(s) for s in api.post("/game/shows/show/card-draft").json()["segments"]]
    assert api.post("/game/shows/show/card-draft/book", json={"segments": segments}).status_code == 200

    again = api.post("/game/shows/show/card-draft")
    assert again.status_code == 409
    assert "empty card" in again.text
    assert api.post("/game/shows/show/card-draft/book", json={"segments": segments}).status_code == 409
    assert api.post("/game/shows/done/card-draft").status_code == 409


def test_a_rival_promoter_cannot_draft_or_book_your_show(sessions, client):
    rival = client("u-rival")
    assert rival.post("/game/shows/show/card-draft").status_code in (403, 404)
    book = rival.post("/game/shows/show/card-draft/book",
                      json={"segments": [{"kind": "match", "participant_ids": ["ace", "blaze"]}]})
    assert book.status_code in (403, 404)
    assert _segment_count(sessions) == 0


def test_orders_reach_the_draft_and_the_result_can_be_booked(client):
    api = client("u-p")
    drafted = api.post("/game/shows/show/card-draft", json={
        "must_use": ["gale"], "winners": ["flint"], "keep_apart": [["blaze", "cobra"]], "keep_off": ["ace"]})
    assert drafted.status_code == 200, drafted.text
    body = drafted.json()
    matches = [s for s in body["segments"] if s["kind"] == "match"]
    sides = [{p["id"] for p in m["participants"]} for m in matches]
    assert body["missed_orders"] == []
    assert any("gale" in s for s in sides) and not any("ace" in s for s in sides)
    assert not any({"blaze", "cobra"} <= s for s in sides)
    assert [m["planned_winner_id"] for m, s in zip(matches, sides) if "flint" in s] == ["flint"]
    booking = [{"kind": "match", "participant_ids": [p["id"] for p in m["participants"]], "match_type": m["match_type"],
                "planned_winner_id": m["planned_winner_id"], "is_title_match": m["is_title_match"],
                "championship_id": m["championship_id"]} for m in matches]
    assert api.post("/game/shows/show/card-draft/book", json={"segments": booking}).status_code == 200
