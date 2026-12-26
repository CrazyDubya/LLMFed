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
from game_service import card_draft_service, llm_policy, surprise_service
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, PPVEventDB, PlayerDB, ShowDB, ShowSegmentDB,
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
            "planned_winner_id", "planned_finish", "request_id", "wrestler_id",
            "angle_kind", "target_wrestler_id", "surprise"}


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


def _add_roster_wrestlers(db, count, *, prefix="extra", start_pop=45, last_booked_date="2026-03-25"):
    ids = []
    for i in range(count):
        wid = f"{prefix}-{i}"
        db.add(GameWrestlerDB(
            id=wid, world_id="w", name=f"{prefix.title()} {i}",
            popularity=start_pop - i, condition=90,
            alignment="face" if i % 2 == 0 else "heel",
            last_booked_date=last_booked_date,
        ))
        db.flush()
        db.add(WrestlerStatsDB(wrestler_id=wid))
        db.add(ContractDB(
            id=f"c-{wid}", world_id="w", federation_id="home", wrestler_id=wid,
            salary_weekly=1500, start_date="2026-01-01", end_date="2027-01-01",
        ))
        ids.append(wid)
    db.flush()
    return ids


def test_draft_preserves_and_books_feud_angle(sessions, client, monkeypatch):
    monkeypatch.setattr(surprise_service, "NPC_CHANCE", 0.0)
    with sessions.begin() as db:
        for w in db.query(GameWrestlerDB).all():
            w.last_booked_date = "2026-03-28"
        top = _add_roster_wrestlers(db, 10, prefix="top", start_pop=95)
        _add_roster_wrestlers(db, 6, prefix="low", start_pop=35)
        # Two higher-heat feuds take MAX_STORYLINE_MATCHES_PER_SHOW (2); sl-angle is left for _npc_angle.
        db.add(StorylineDB(
            id="sl-2", world_id="w", federation_id="home", name="Ace vs Flint",
            storyline_type="feud", status="active", heat=75,
        ))
        db.add(StorylineDB(
            id="sl-angle", world_id="w", federation_id="home", name="Angle Feud",
            storyline_type="feud", status="climax", heat=60,
        ))
        db.flush()
        db.add_all([
            StorylineParticipantDB(storyline_id="sl-2", wrestler_id="ace"),
            StorylineParticipantDB(storyline_id="sl-2", wrestler_id="flint"),
            StorylineParticipantDB(storyline_id="sl-angle", wrestler_id=top[0]),
            StorylineParticipantDB(storyline_id="sl-angle", wrestler_id=top[1]),
        ])

    api = client("u-p")
    draft = api.post("/game/shows/show/card-draft")
    assert draft.status_code == 200, draft.text
    segments = draft.json()["segments"]
    angles = [s for s in segments if s["kind"] == "angle"]
    assert len(angles) == 1
    angle = angles[0]
    assert angle["angle_kind"] == "attack"
    assert {angle["wrestler_id"], angle["target_wrestler_id"]} == {top[0], top[1]}
    assert angle["surprise"] is False
    assert "Angle Feud" in angle["reason"]

    booked = api.post("/game/shows/show/card-draft/book", json={"segments": [_as_booking(s) for s in segments]})
    assert booked.status_code == 200, booked.text
    booked_segs = booked.json()["segments"]
    assert len(booked_segs) == len(segments)
    booked_angles = [s for s in booked_segs if s["segment_type"] in ("backstage", "interview", "angle")]
    assert len(booked_angles) == 1
    assert booked_angles[0]["angle_kind"] == "attack"


def test_draft_preserves_and_books_surprise_with_metadata_and_privacy(sessions, client, monkeypatch):
    monkeypatch.setattr(surprise_service, "NPC_CHANCE", 1.0)
    with sessions.begin() as db:
        for w in db.query(GameWrestlerDB).all():
            w.last_booked_date = "2026-03-28"
        _add_roster_wrestlers(db, 10, prefix="top", start_pop=95, last_booked_date="2026-03-28")
        _add_roster_wrestlers(db, 6, prefix="low", start_pop=35, last_booked_date="2026-03-28")
        # A fresh debut at the top of the unbooked pool (eligible for npc_pick >= 50).
        db.add(GameWrestlerDB(
            id="nova", world_id="w", name="Nova", popularity=96, condition=95,
            alignment="face", last_booked_date=None,
        ))
        db.flush()
        db.add(WrestlerStatsDB(wrestler_id="nova"))
        db.add(ContractDB(
            id="c-nova", world_id="w", federation_id="home", wrestler_id="nova",
            salary_weekly=2000, start_date="2026-03-30", end_date="2027-03-30",
        ))

    api = client("u-p")
    draft = api.post("/game/shows/show/card-draft")
    assert draft.status_code == 200, draft.text
    segments = draft.json()["segments"]
    surprises = [s for s in segments if s["kind"] == "angle" and s.get("surprise")]
    assert len(surprises) == 1
    assert surprises[0]["wrestler_id"] == "nova"
    assert surprises[0]["surprise_type"] == "debut"
    assert "Secret debut" in surprises[0]["reason"]

    booked = api.post("/game/shows/show/card-draft/book", json={"segments": [_as_booking(s) for s in segments]})
    assert booked.status_code == 200, booked.text
    with sessions() as db:
        segs = db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == "show").order_by(ShowSegmentDB.position).all()
        surprise_seg = next(s for s in segs if surprise_service.surprise_of(s))
        info = surprise_service.surprise_of(surprise_seg)
        assert info["type"] == "debut"
        assert info["wrestler_id"] == "nova"
        assert surprise_service.public_view(surprise_seg) is True

    # Rival promoter viewing the card must not see the surprise cast.
    rival_card = client("u-rival").get("/game/shows/show/card")
    assert rival_card.status_code == 200
    hidden = [s for s in rival_card.json()["segments"] if s["description"] == surprise_service.HIDDEN_DESCRIPTION]
    assert len(hidden) == 1
    assert hidden[0]["promo_speaker"] is None
    assert hidden[0]["surprise_type"] is None


def test_draft_and_book_ten_wrestler_crown_jewel_battle_royal(sessions, client):
    with sessions.begin() as db:
        _add_roster_wrestlers(db, 10, prefix="br", start_pop=65)
        ppv_show = ShowDB(
            id="cj-show", world_id="w", federation_id="home",
            name="Crown Jewel", show_type="ppv", game_date=TODAY,
        )
        db.add(ppv_show)
        db.flush()
        db.add(PPVEventDB(
            id="cj-ppv", world_id="w", federation_id="home",
            name="Crown Jewel", scheduled_date=TODAY, show_id="cj-show",
            is_crown_jewel=True,
            planned_main_event={"wrestler_ids": ["ace", "blaze"], "match_type": "singles", "title_id": "belt"},
            planned_matches=[{"wrestler_ids": ["cobra", "dash"], "match_type": "singles"}],
        ))

    api = client("u-p")
    draft = api.post("/game/shows/cj-show/card-draft")
    assert draft.status_code == 200, draft.text
    segments = draft.json()["segments"]
    brs = [s for s in segments if s["kind"] == "match" and s.get("match_type") == "battle_royal"]
    assert len(brs) == 1
    assert len(brs[0]["participants"]) == 10

    booked = api.post("/game/shows/cj-show/card-draft/book", json={"segments": [_as_booking(s) for s in segments]})
    assert booked.status_code == 200, booked.text
    booked_br = next(s for s in booked.json()["segments"] if s["match_type"] == "battle_royal")
    assert len(booked_br["participants"]) == 10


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
