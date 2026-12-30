"""Surprises: secret debuts, returns and legends, the leaks that spoil them, and the pop on the night."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api_gateway.security import create_access_token
from game_service import angle_service, rng, surprise_service
from models.core_models import WorldSpectatorDB
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, ShowDB, ShowSegmentDB, UserDB,
    WorldDB, WorldNewsDB, WrestlerStatsDB,
)
from models.press_models import ReporterDB
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _world(db, *, today="2026-03-01", show_date="2026-03-08"):
    db.add(WorldDB(id="w1", name="W", current_game_date=today, current_tick=3))
    db.add(GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=False,
                            prestige=50, budget=50000, is_active=True))
    show = ShowDB(world_id="w1", federation_id="f1", name="Mayhem", show_type="weekly", game_date=show_date)
    db.add(show)
    db.flush()
    return show


def _wrestler(db, name, *, popularity=60, last_booked=None, signed="2026-01-01", retired=None):
    w = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=name, popularity=popularity,
                       condition=90, last_booked_date=last_booked, retirement_date=retired,
                       is_active=retired is None)
    db.add(w)
    db.flush()
    db.add(WrestlerStatsDB(wrestler_id=w.id, charisma=60, mic_skill=60))
    if signed and retired is None:
        db.add(ContractDB(world_id="w1", wrestler_id=w.id, federation_id="f1", start_date=signed))
    db.flush()
    return w


def _run(db, show, seg, momentum_log=None):
    logged = []
    log = lambda *args, **kw: logged.append(args)  # noqa: E731
    surprise_service.prepare(db, seg, show)
    rating, lines = angle_service.run(db, seg, show, show.game_date, log)
    rating, momentum, more = surprise_service.reveal(db, seg, show, rating, log)
    return rating, momentum, lines + more, logged


def test_kind_follows_the_wrestler(db):
    _world(db)
    rookie = _wrestler(db, "Rookie")
    away = _wrestler(db, "Away", last_booked="2026-01-15")
    busy = _wrestler(db, "Busy", last_booked="2026-02-27")
    legend = _wrestler(db, "Legend", retired="2020-01-01")
    free = _wrestler(db, "Free", signed=None)
    kind = lambda w: surprise_service.kind_for(db, w, "f1", "2026-03-08")  # noqa: E731
    assert [kind(w) for w in (rookie, away, busy, legend, free)] == ["debut", "return", None, "legend", None]
    assert "isn't signed" in surprise_service.why_not(db, free, "f1", "2026-03-08")
    assert "on TV lately" in surprise_service.why_not(db, busy, "f1", "2026-03-08")


def test_booked_surprise_hides_the_name_until_the_show(db):
    show = _world(db)
    rookie, foe = _wrestler(db, "Rookie"), _wrestler(db, "Foe", last_booked="2026-02-27")
    seg = surprise_service.book(db, show, "attack", rookie.id, foe.id)
    assert seg.description == surprise_service.HIDDEN_DESCRIPTION
    info = surprise_service.surprise_of(seg)
    assert info["type"] == "debut" and info["revealed"] is False and info["leaked_by"] is None
    assert surprise_service.public_view(seg)
    assert surprise_service.planned(db, "w1") == [seg]

    with pytest.raises(ValueError, match="already a surprise"):
        surprise_service.book(db, show, "interview", rookie.id)
    with pytest.raises(ValueError, match="on TV lately"):
        surprise_service.book(db, show, "interview", foe.id)


def test_surprise_cannot_be_booked_months_ahead(db):
    show = _world(db, show_date="2026-06-01")
    rookie = _wrestler(db, "Rookie")
    with pytest.raises(ValueError, match="days ahead"):
        surprise_service.book(db, show, "interview", rookie.id)


def test_debut_pops_the_crowd_and_lifts_the_wrestler(db):
    show = _world(db)
    rookie, foe = _wrestler(db, "Rookie", popularity=60), _wrestler(db, "Foe", last_booked="2026-02-27")
    plain = angle_service.add_to_card(db, show, "attack", foe, rookie, position=2)
    plain_rating, _ = angle_service.run(db, plain, show, show.game_date, lambda *a, **k: None)
    seg = surprise_service.book(db, show, "attack", rookie.id, foe.id, position=1)

    rating, momentum, lines, logged = _run(db, show, seg)
    info = surprise_service.surprise_of(seg)
    assert info["revealed"] and info["pop"] == 8 + 6
    assert seg.description == "Debut! Rookie arrives and attacks Foe"
    assert seg.rating == rating and rating > 0
    assert info["rating_bonus"] == pytest.approx(14 / 20)
    assert momentum == round(14 / 3)
    assert rookie.popularity == 60 + round(14 / 5)
    assert rookie.last_booked_date == show.game_date
    assert any("Nobody saw Rookie coming" in line for line in lines)
    assert any(entry[0] == "surprise_debut" for entry in logged)
    assert not surprise_service.public_view(seg)
    assert surprise_service.planned(db, "w1") == []


def test_return_pop_grows_with_time_away(db):
    show = _world(db)
    short = _wrestler(db, "Short", popularity=50, last_booked="2026-02-01")
    long = _wrestler(db, "Long", popularity=50, last_booked="2025-09-01", signed="2025-01-01")
    a = surprise_service.book(db, show, "interview", short.id, position=1)
    b = surprise_service.book(db, show, "interview", long.id, position=2)
    _run(db, show, a)
    _run(db, show, b)
    assert surprise_service.surprise_of(a)["pop"] == 10 + 35 // 14 + 5
    assert surprise_service.surprise_of(b)["pop"] == 10 + 10 + 5  # capped at 10 for time away
    assert a.description == "Short is back"


def test_legend_works_one_night_for_a_fee_and_starts_no_feud(db):
    show = _world(db)
    legend = _wrestler(db, "Old Timer", popularity=80, retired="2019-05-01")
    champ = _wrestler(db, "Champ", last_booked="2026-02-27")
    seg = surprise_service.book(db, show, "backstage", legend.id, champ.id)
    assert surprise_service.surprise_of(seg)["type"] == "legend"
    _run(db, show, seg)
    info = surprise_service.surprise_of(seg)
    assert info["pop"] == 15 + 16
    assert info["fee"] == 8000.0
    assert db.get(GameFederationDB, "f1").budget == 50000 - 8000
    assert legend.popularity == 80 and legend.retirement_date == "2019-05-01" and not legend.is_active
    from models.game_models import StorylineDB
    assert db.query(StorylineDB).count() == 0
    assert seg.description == "Legend Old Timer appears for one night and confronts Champ"


def test_leak_posts_a_spoiler_and_halves_the_pop(db):
    show = _world(db)
    db.add(ReporterDB(world_id="w1", key="ledger", name="Dutch Kowalczyk", outlet="The Ledger",
                      style="insider", sources={"f1": 100}))
    rookie = _wrestler(db, "Rookie", popularity=60)
    seg = surprise_service.book(db, show, "interview", rookie.id)
    world = db.get(WorldDB, "w1")
    chance, writer = surprise_service.leak_chance(db, "w1", "f1")
    assert writer.key == "ledger" and chance == pytest.approx(0.01 + 0.06)

    surprise_service.LEAK_BASE, saved = 1.0, surprise_service.LEAK_BASE
    try:
        lines = surprise_service.tick(db, world, "2026-03-02", lambda *a, **k: None)
    finally:
        surprise_service.LEAK_BASE = saved
    assert lines and "Rookie" in lines[0]
    news = db.query(WorldNewsDB).one()
    assert news.category == "rumors" and not news.is_kayfabe
    assert "Rookie" in news.headline and "Mayhem" in news.headline
    info = surprise_service.surprise_of(seg)
    assert info["leaked_by"] == "ledger" and info["leaked_on"] == "2026-03-02"

    # Once leaked, it doesn't leak again.
    surprise_service.LEAK_BASE = 1.0
    try:
        assert surprise_service.tick(db, world, "2026-03-03", lambda *a, **k: None) == []
    finally:
        surprise_service.LEAK_BASE = saved

    _, _, lines, _ = _run(db, show, seg)
    assert surprise_service.surprise_of(seg)["pop"] == round((8 + 6) * 0.5)
    assert any("after the leak" in line for line in lines)


def test_leak_rolls_are_repeatable_and_leave_random_alone(db):
    import random
    show = _world(db)
    db.get(WorldDB, "w1").world_config = {"seed": 1234}
    rookie = _wrestler(db, "Rookie")
    surprise_service.book(db, show, "interview", rookie.id)
    world = db.get(WorldDB, "w1")
    random.seed(5)
    expected = random.random()
    random.seed(5)
    surprise_service.tick(db, world, "2026-03-02", lambda *a, **k: None)
    assert random.random() == expected
    first = rng.isolated_roll(world, "surprise-leak:x:2026-03-02", unseeded_fallback="derive")
    assert rng.isolated_roll(world, "surprise-leak:x:2026-03-02", unseeded_fallback="derive") == first


def test_ai_booker_can_spring_a_return(db):
    show = _world(db, today="2026-03-08")
    db.get(GameFederationDB, "f1").is_npc = True
    back = _wrestler(db, "Comeback Kid", popularity=70, last_booked="2026-01-01")
    _wrestler(db, "Busy Heel", last_booked="2026-03-01").alignment = "heel"
    surprise_service.NPC_CHANCE, saved = 1.0, surprise_service.NPC_CHANCE
    try:
        seg = surprise_service.npc_surprise(db, show, set(), position=3)
    finally:
        surprise_service.NPC_CHANCE = saved
    assert seg is not None and seg.angle["kind"] == "attack"
    info = surprise_service.surprise_of(seg)
    assert info["type"] == "return" and info["wrestler_id"] == back.id
    assert seg.description == surprise_service.HIDDEN_DESCRIPTION


def test_ai_booker_skips_when_nobody_fits(db):
    show = _world(db, today="2026-03-08")
    _wrestler(db, "Busy", popularity=70, last_booked="2026-03-01")
    _wrestler(db, "Quiet rookie", popularity=30)
    surprise_service.NPC_CHANCE, saved = 1.0, surprise_service.NPC_CHANCE
    try:
        assert surprise_service.npc_surprise(db, show, set(), position=1) is None
    finally:
        surprise_service.NPC_CHANCE = saved


# -- through the API ----------------------------------------------------------------------

def _sign(b, wrestler_id):
    with b.sessions.begin() as s:
        s.add(ContractDB(world_id=b.world_id, wrestler_id=wrestler_id, federation_id=b.federation_id,
                         start_date="2026-01-01"))


def test_surprise_route_books_and_hides_the_name_from_outsiders(booking_client):  # noqa: F811
    b = booking_client
    rookie, foe = b.roster_ids[0], b.roster_ids[1]
    _sign(b, rookie)
    _sign(b, foe)
    booked = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "attack", "wrestler_id": rookie, "target_wrestler_id": foe, "surprise": True,
    })
    assert booked.status_code == 201, booked.text
    body = booked.json()
    assert body["surprise_type"] == "debut" and body["surprise_leaked"] is False
    assert body["description"] == "Surprise appearance"
    assert body["promo_speaker"]["wrestler_id"] == rookie

    own = b.client.get(f"/game/shows/{b.show_id}/card").json()
    seg = next(s for s in own["segments"] if s["segment_type"] == "angle")
    assert seg["promo_speaker"]["wrestler_id"] == rookie and seg["surprise_type"] == "debut"

    with b.sessions.begin() as s:
        other = UserDB(username="nosy", email="nosy@example.test", password_hash="unused")
        s.add(other)
        s.flush()
        s.add(WorldSpectatorDB(world_id=b.world_id, user_id=other.id))
        token = create_access_token({"sub": other.id})
    theirs = b.client.get(f"/game/shows/{b.show_id}/card", headers={"Authorization": f"Bearer {token}"})
    assert theirs.status_code == 200, theirs.text
    seg = next(s for s in theirs.json()["segments"] if s["segment_type"] == "angle")
    assert seg["description"] == "Surprise appearance"
    assert seg["promo_speaker"] is None and seg["promo_target"] is None
    assert seg["surprise_type"] is None and seg["angle_kind"] == "attack"


def test_surprise_route_explains_who_cannot_be_a_surprise(booking_client):  # noqa: F811
    b = booking_client
    with b.sessions.begin() as s:
        s.query(ContractDB).filter_by(wrestler_id=b.roster_ids[0]).delete()
    response = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "interview", "wrestler_id": b.roster_ids[0], "surprise": True,
    })
    assert response.status_code == 400, response.text
    assert "isn't signed" in response.json()["message"]


def test_surprise_runs_with_the_show(booking_client):  # noqa: F811
    b = booking_client
    rookie, foe = b.roster_ids[0], b.roster_ids[1]
    _sign(b, rookie)
    _sign(b, foe)
    show = b.client.post(f"/game/federations/{b.federation_id}/shows",
                         json={"name": "Same-day show", "game_date": "2026-01-04"}).json()
    b.client.post(f"/game/shows/{show['id']}/matches", json={"participant_ids": [b.bench_id, b.roster_ids[3]]})
    booked = b.client.post(f"/game/shows/{show['id']}/angles", json={
        "kind": "attack", "wrestler_id": rookie, "target_wrestler_id": foe, "surprise": True,
    })
    assert booked.status_code == 201, booked.text
    assert b.client.post(f"/game/worlds/{b.world_id}/tick").status_code == 200
    card = b.client.get(f"/game/shows/{show['id']}/card").json()
    seg = next(s for s in card["segments"] if s["segment_type"] == "angle")
    assert seg["is_completed"] and seg["surprise_pop"] and seg["surprise_pop"] > 0
    assert seg["description"].startswith("Debut! Wrestler 0 arrives")
    with b.sessions() as s:
        assert s.query(GameNarrativeLogDB).filter_by(event_type="surprise_debut").count() == 1
        assert s.query(ShowSegmentDB).filter_by(show_id=show["id"], segment_type="angle").one().angle["surprise"]["revealed"]


def test_surprise_legend_allows_contracted_target_and_rejects_rival_target(booking_client):  # noqa: F811
    b = booking_client
    legend_id, contracted_id, rival_wrestler_id = b.roster_ids[0], b.roster_ids[1], b.roster_ids[2]
    _sign(b, contracted_id)
    with b.sessions.begin() as s:
        s.query(ContractDB).filter(ContractDB.wrestler_id.in_([legend_id, rival_wrestler_id])).delete()
        legend = s.get(GameWrestlerDB, legend_id)
        legend.retirement_date = "2020-01-01"
        legend.is_active = False
        rival = GameFederationDB(world_id=b.world_id, name="Rival Fed")
        s.add(rival)
        s.flush()
        s.add(ContractDB(world_id=b.world_id, federation_id=rival.id,
                         wrestler_id=rival_wrestler_id, start_date="2026-01-01"))

    rejected = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "attack", "wrestler_id": legend_id, "target_wrestler_id": rival_wrestler_id, "surprise": True,
    })
    assert rejected.status_code == 400, rejected.text
    assert "active roster" in rejected.json()["message"]

    allowed = b.client.post(f"/game/shows/{b.show_id}/angles", json={
        "kind": "backstage", "wrestler_id": legend_id, "target_wrestler_id": contracted_id, "surprise": True,
    })
    assert allowed.status_code == 201, allowed.text
    assert allowed.json()["surprise_type"] == "legend"
