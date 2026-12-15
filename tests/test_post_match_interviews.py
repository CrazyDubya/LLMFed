"""Post-match interviews: written by the promoter and judged, or cut by an AI promotion, with call-outs to the Locker Room."""

import random
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import interview_service, live_show_service, llm_policy, promo_judge, show_service
from game_service import show_simulation_service as sim
from models.core_models import UserDB
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, PostMatchInterviewDB,
    WorldDB, WrestlerIntentDB,
)

OWNER, RIVAL = "owner", "rival"
URL = "/game/shows/{}/interviews"
WORDS = ("You all saw what happened tonight. I beat the best this company has, "
         "and next week I want somebody tougher. Remember my name.")


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (OWNER, RIVAL):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": OWNER}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        engine.dispose()


def _world(as_user, user=OWNER, seed=7):
    response = as_user(user).post("/game/new-game", json={
        "world": {"name": f"{user} world", "world_config": {"seed": seed}},
        "player": {"player_type": "promoter", "federation_name": f"{user} Wrestling"},
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return body["world_id"], body["federation_id"]


def _staff(db, wid, fid, n=6):
    contracts = (db.query(ContractDB).join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id)
                 .filter(GameWrestlerDB.world_id == wid, ContractDB.status == "active",
                         ContractDB.federation_id != fid, GameWrestlerDB.is_injured.is_not(True),
                         GameWrestlerDB.is_active.is_(True))
                 .order_by(ContractDB.id).all())
    by_gender = {}
    for c in contracts:
        by_gender.setdefault(db.get(GameWrestlerDB, c.wrestler_id).gender, []).append(c)
    picked = max(by_gender.values(), key=len)[:n]
    for c in picked:
        c.federation_id = fid
    db.flush()
    return [c.wrestler_id for c in picked]


def _played_show(db, wid, fid, ids):
    world = db.get(WorldDB, wid)
    show = show_service.create_show(db, wid, fid, "Monday Brawl", game_date=world.current_game_date)
    seg = show_service.book_match(db, show.id, wid, ids[:2], "singles")
    sim.simulate_show(db, show, world, live_show_service.narrative_logger(db, world))
    return show.id, seg.match_id


def test_promoter_cuts_an_interview_and_the_call_out_goes_to_the_locker_room(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        show_id, match_id = _played_show(db, wid, fid, ids)
    view = as_user(OWNER).get(URL.format(show_id))
    assert view.status_code == 200, view.text
    row = next(m for m in view.json()["matches"] if m["match_id"] == match_id)
    assert row["can_interview"] and {s["id"] for s in row["speakers"]} == set(ids[:2])
    assert ids[2] in {t["id"] for t in view.json()["call_targets"][ids[0]]}

    assert as_user(RIVAL).get(URL.format(show_id)).status_code == 403
    assert as_user(RIVAL).post(URL.format(show_id), json={
        "match_id": match_id, "wrestler_id": ids[0], "content": WORDS}).status_code == 403

    bad = as_user(OWNER).post(URL.format(show_id), json={"match_id": match_id, "wrestler_id": ids[3], "content": WORDS})
    assert bad.status_code == 409 and "in the match" in bad.json()["message"]
    assert as_user(OWNER).post(URL.format(show_id), json={
        "match_id": match_id, "wrestler_id": ids[0], "content": "too short"}).status_code == 422

    cut = as_user(OWNER).post(URL.format(show_id), json={
        "match_id": match_id, "wrestler_id": ids[0], "content": WORDS,
        "call": "call_out", "target_wrestler_id": ids[2]})
    assert cut.status_code == 200, cut.text
    interview = cut.json()["interview"]
    assert interview["written_by"] == "player" and 0.5 <= interview["quality"] <= 5
    assert "Locker Room" in interview["outcome"]
    with sessions() as db:
        intent = db.query(WrestlerIntentDB).filter_by(wrestler_id=ids[0], intent_type="challenge").one()
        assert intent.target_wrestler_id == ids[2] and intent.source == "player" and intent.status == "pending"
        assert "Monday Brawl" in intent.payload["reasoning"]

    again = as_user(OWNER).post(URL.format(show_id), json={"match_id": match_id, "wrestler_id": ids[1], "content": WORDS})
    assert again.status_code == 409 and "already spoke" in again.json()["message"]


def test_title_shot_and_turn_calls(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        champ = ChampionshipDB(world_id=wid, federation_id=fid, name="Grand Title", prestige=90,
                               division="open", current_holder_id=ids[5], current_reign_start="2026-01-01")
        db.add(champ)
        db.flush()
        champ_id = champ.id
        first = _played_show(db, wid, fid, ids)
        second = _played_show(db, wid, fid, ids[2:])
        db.get(GameWrestlerDB, ids[2]).alignment = "face"
        db.get(GameWrestlerDB, ids[2]).is_npc = True

    shot = as_user(OWNER).post(URL.format(first[0]), json={
        "match_id": first[1], "wrestler_id": ids[0], "content": WORDS, "call": "title_shot"})
    assert shot.status_code == 200, shot.text
    assert shot.json()["interview"]["championship_name"] == "Grand Title"

    turn = as_user(OWNER).post(URL.format(second[0]), json={
        "match_id": second[1], "wrestler_id": ids[2], "content": WORDS, "call": "turn_heel"})
    assert turn.status_code == 200, turn.text
    with sessions() as db:
        intent = db.query(WrestlerIntentDB).filter_by(wrestler_id=ids[0], intent_type="title_shot").one()
        assert intent.championship_id == champ_id
        assert db.get(GameWrestlerDB, ids[2]).alignment == "heel"


def test_interviews_close_a_week_after_the_show(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        show_id, match_id = _played_show(db, wid, fid, ids)
        world = db.get(WorldDB, wid)
        world.current_game_date = (date.fromisoformat(world.current_game_date) + timedelta(days=8)).isoformat()
    view = as_user(OWNER).get(URL.format(show_id)).json()
    assert not view["matches"][0]["can_interview"]
    late = as_user(OWNER).post(URL.format(show_id), json={"match_id": match_id, "wrestler_id": ids[0], "content": WORDS})
    assert late.status_code == 409 and "close" in late.json()["message"]


def test_draft_gives_words_to_edit_and_saves_nothing(api, monkeypatch):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        show_id, match_id = _played_show(db, wid, fid, ids)
    draft = as_user(OWNER).post(URL.format(show_id) + "/draft", json={
        "match_id": match_id, "wrestler_id": ids[0], "call": "call_out", "target_wrestler_id": ids[2]})
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["written_by"] == "template" and len(body["content"]) >= interview_service.MIN_CHARS
    with sessions() as db:
        target = db.get(GameWrestlerDB, ids[2]).name
        assert target in body["content"]
        assert db.query(PostMatchInterviewDB).count() == 0

    seen = {}

    def fake_llm(system, user, fallback, temperature=0.8, max_tokens=200, feature=""):
        seen["feature"] = feature
        return "I won tonight and I want more. Bring me the next one, any night you like."
    monkeypatch.setattr("game_service.character_agent._llm_call", fake_llm)
    ai = as_user(OWNER).post(URL.format(show_id) + "/draft", json={"match_id": match_id, "wrestler_id": ids[0]})
    assert ai.json()["written_by"] == "ai" and seen["feature"] == "post_match"
    assert "post_match" in llm_policy.KEY_MOMENT_FEATURES


def test_judged_quality_moves_popularity(api, monkeypatch):
    as_user, sessions = api
    wid, fid = _world(as_user)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        good = _played_show(db, wid, fid, ids)
        bad = _played_show(db, wid, fid, ids[2:])
        pops = {i: db.get(GameWrestlerDB, i).popularity for i in (ids[0], ids[2])}
    monkeypatch.setattr(promo_judge, "judge", lambda content, ctx: promo_judge.Verdict(5.0, "Great", "rules"))
    monkeypatch.setattr(promo_judge, "delivery_score", lambda stats, gimmick=None: 5.0)
    as_user(OWNER).post(URL.format(good[0]), json={"match_id": good[1], "wrestler_id": ids[0], "content": WORDS})
    monkeypatch.setattr(promo_judge, "judge", lambda content, ctx: promo_judge.Verdict(0.0, "Flat", "rules"))
    monkeypatch.setattr(promo_judge, "delivery_score", lambda stats, gimmick=None: 0.5)
    as_user(OWNER).post(URL.format(bad[0]), json={"match_id": bad[1], "wrestler_id": ids[2], "content": WORDS})
    with sessions() as db:
        assert db.get(GameWrestlerDB, ids[0]).popularity == min(100, pops[ids[0]] + 2)
        assert db.get(GameWrestlerDB, ids[2]).popularity == max(0, pops[ids[2]] - 1)


def test_an_ai_promotion_cuts_its_own_interview_without_touching_the_shared_random_stream(api, monkeypatch):
    as_user, sessions = api
    wid, _ = _world(as_user)
    monkeypatch.setattr(interview_service, "AI_CHANCE", 1.0)
    with sessions.begin() as db:
        world = db.get(WorldDB, wid)
        rosters = {f.id: [c.wrestler_id for c in db.query(ContractDB).filter_by(federation_id=f.id, status="active")]
                   for f in db.query(GameFederationDB).filter_by(world_id=wid, is_npc=True)}
        npc = db.get(GameFederationDB, max(rosters, key=lambda k: (len(rosters[k]), k)))
        people = [db.get(GameWrestlerDB, r) for r in sorted(rosters[npc.id])]
        people = [p for p in people if p.is_active and not p.is_injured]
        a = people[0]
        b = next(p for p in people[1:] if p.gender == a.gender)
        show = show_service.create_show(db, wid, npc.id, "AI Night", game_date=world.current_game_date)
        seg = show_service.book_match(db, show.id, wid, [a.id, b.id], "singles")
        sim.simulate_show(db, show, world, live_show_service.narrative_logger(db, world))
        match = db.get(MatchDB, seg.match_id)
        interview = db.query(PostMatchInterviewDB).filter_by(match_id=match.id).one()
        assert interview.wrestler_id == match.winner_id
        assert interview.written_by == "template" and interview.quality is not None

        # Run it again on a fresh copy of the same night: same words, and the global stream is untouched.
        db.delete(interview)
        db.flush()
        segments = sim.card_segments(db, show)
        state = random.getstate()
        again = interview_service.ai_after_show(db, world, show, segments, lambda *a, **k: None)
        assert random.getstate() == state
        assert again.wrestler_id == interview.wrestler_id
        assert again.content.split(".")[0] == interview.content.split(".")[0]


def test_a_player_promotion_gets_no_ai_interview(api, monkeypatch):
    as_user, sessions = api
    wid, fid = _world(as_user)
    monkeypatch.setattr(interview_service, "AI_CHANCE", 1.0)
    with sessions.begin() as db:
        ids = _staff(db, wid, fid)
        _played_show(db, wid, fid, ids)
        assert db.query(PostMatchInterviewDB).count() == 0
        assert db.query(MatchDB).filter(MatchDB.world_id == wid).count() >= 1
