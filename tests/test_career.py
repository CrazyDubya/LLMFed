"""Wrestler career mode: pitches, agents, working hurt, side gigs, posts and the farewell tour."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import career_service as career, intent_service, show_service
from game_service.persona_service import get_active_gimmick
from game_service.show_simulation_service import simulate_show
from game_service.world_service import create_world
from models.game_models import (
    Base, CareerMoveDB, CareerProfileDB, ContractDB, GameFederationDB, GameNarrativeLogDB,
    GimmickHistoryDB, PlayerDB, SocialMediaPostDB, UserDB,
)


def _log(*_args, **_kwargs):
    return None


def _seed(db):
    world = create_world(db, "Careers", world_config={"seed": 33, "intergender": True})
    db.flush()
    feds = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).all()
    rosters = {f.id: intent_service.roster(db, world.id, f.id) for f in feds}
    home = next(f for f in feds if len(rosters[f.id]) >= 6)
    other = next(f for f in feds if f.id != home.id and len(rosters[f.id]) >= 2)
    for uid in ("u-booker", "u-star", "u-loner", "u-out"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    db.flush()
    star, loner = rosters[home.id][0], rosters[other.id][0]
    db.add(PlayerDB(user_id="u-booker", world_id=world.id, player_type="promoter", federation_id=home.id))
    db.add(PlayerDB(user_id="u-star", world_id=world.id, player_type="wrestler", wrestler_id=star.id))
    db.add(PlayerDB(user_id="u-loner", world_id=world.id, player_type="wrestler", wrestler_id=loner.id))
    db.flush()
    return world, home, rosters[home.id], star, loner


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def world(db):
    return _seed(db)


def _stale(db, w, staleness):
    current = get_active_gimmick(db, w.id)
    if current is None:
        current = GimmickHistoryDB(wrestler_id=w.id, gimmick_name=w.name, archetype="anti_hero",
                                   start_date="2026-01-01", is_active=True)
        db.add(current)
    current.staleness = staleness
    db.flush()


def _pitch(db, world, w, name="The Night Shift"):
    return career.pitch(db, world, w.id, name, "silent_assassin", "heel", "Works only after midnight.", _log)


def test_an_ai_booker_takes_a_stale_act_and_passes_on_a_serial_changer(db, world):
    w, _home, _roster, _star, loner = world
    _stale(db, loner, 100)
    loner.morale, loner.gimmick_changes = 90, 0
    m = _pitch(db, w, loner)
    assert m.status == "approved" and m.detail["booker_score"] >= career.APPROVE_AT
    assert get_active_gimmick(db, loner.id).gimmick_name == "The Night Shift"
    assert loner.alignment == "heel" and loner.gimmick_changes == 1
    with pytest.raises(ValueError, match="won't hear another pitch"):
        _pitch(db, w, loner, "Again")

    db.query(CareerMoveDB).delete()
    _stale(db, loner, 0)
    loner.morale, loner.gimmick_changes = 10, 6
    m = _pitch(db, w, loner, "Seventh Try")
    assert m.status == "turned_down"
    assert get_active_gimmick(db, loner.id).gimmick_name == "The Night Shift"


def test_a_player_promoter_decides_the_pitch(db, world):
    w, home, _roster, star, _loner = world
    m = _pitch(db, w, star)
    assert m.status == "pending"
    with pytest.raises(ValueError, match="still with the booker"):
        _pitch(db, w, star, "Another")
    (row,) = career.promoter_pitches(db, w.id, home.id)
    assert row["gimmick_name"] == "The Night Shift" and row["wrestler_id"] == star.id
    career.decide_pitch(db, w, home.id, m.id, True, "Love it.", _log)
    assert m.status == "approved" and "Love it." in m.outcome
    assert get_active_gimmick(db, star.id).gimmick_name == "The Night Shift"
    with pytest.raises(ValueError, match="already been decided"):
        career.decide_pitch(db, w, home.id, m.id, False, None, _log)
    assert career.promoter_pitches(db, w.id, home.id) == []


def test_a_free_agent_is_whoever_they_say(db, world):
    w, _home, _roster, _star, loner = world
    db.query(ContractDB).filter_by(wrestler_id=loner.id, status="active").update({"status": "terminated"})
    _stale(db, loner, 0)
    loner.gimmick_changes, loner.morale = 9, 0
    m = _pitch(db, w, loner, "Lone Wolf")
    assert m.status == "approved" and "free agent" in m.outcome


def test_agents_change_counter_room(db, world):
    w, _home, _roster, star, _loner = world
    assert career.counter_terms(db, star.id, w, 1.15) == (1.15, False, 0.0)
    career.set_agent(db, w, star.id, "steady")
    assert career.counter_terms(db, star.id, w, 1.15) == (1.20, False, 0.05)
    with pytest.raises(ValueError, match="already your agent"):
        career.set_agent(db, w, star.id, "steady")
    career.set_agent(db, w, star.id, "shark")
    room, _put_off, fee = career.counter_terms(db, star.id, w, 1.15)
    assert room == 1.30 and fee == 0.10


def test_working_hurt_and_sitting_out(db, world):
    w, _home, _roster, star, _loner = world
    with pytest.raises(ValueError, match="not hurt"):
        career.work_hurt(db, w, star.id)
    star.is_injured, star.injury_return_date, star.condition = True, "2026-03-01", 90
    career.work_hurt(db, w, star.id)
    p = career.profile(db, w, star.id)
    assert not star.is_injured and p.hurt_until == "2026-03-01" and star.condition <= career.HURT_CONDITION_CAP
    career.sit_out(db, w, star.id)
    assert star.is_injured and star.injury_return_date == "2026-03-01" and p.hurt_until is None


def test_matches_while_hurt_can_make_it_worse(db, world, monkeypatch):
    w, home, roster, star, _loner = world
    star.is_injured, star.injury_return_date = True, "2026-03-01"
    career.work_hurt(db, w, star.id)
    monkeypatch.setattr(career, "HURT_BASE_RISK", 1.0)
    show = show_service.create_show(db, w.id, home.id, "TV", game_date=w.current_game_date)
    show_service.book_match(db, show.id, w.id, [star.id, roster[1].id], planned_winner_id=star.id)
    db.flush()
    simulate_show(db, show, w, _log)
    db.flush()
    events = career.tick(db, w, w.current_game_date, _log)
    assert events and star.is_injured and star.injury_return_date > "2026-03-01"
    assert career.profile(db, w, star.id).hurt_until is None
    assert db.query(CareerMoveDB).filter_by(wrestler_id=star.id, kind="aggravated").count() == 1


def test_side_gigs_pay_once_a_week(db, world):
    w, _home, _roster, star, _loner = world
    star.popularity, star.condition = 40, 100
    with pytest.raises(ValueError, match="popularity 60"):
        career.side_gig(db, w, star.id, "cameo")
    career.side_gig(db, w, star.id, "signing")
    assert career.profile(db, w, star.id).side_earnings == 1500 and star.condition == 97
    with pytest.raises(ValueError, match="next gig"):
        career.side_gig(db, w, star.id, "seminar")


def test_posts_once_a_day_and_callouts_name_a_target(db, world):
    w, _home, roster, star, _loner = world
    with pytest.raises(ValueError, match="who you're calling out"):
        career.post(db, w, star.id, "You know who you are.", "callout", None)
    m = career.post(db, w, star.id, "Come and get it.", "callout", roster[1].id)
    assert roster[1].name in m.outcome
    sm = db.query(SocialMediaPostDB).filter_by(wrestler_id=star.id).one()
    assert sm.target_wrestler_id == roster[1].id and sm.controversy_level >= 35
    with pytest.raises(ValueError, match="posted today"):
        career.post(db, w, star.id, "More.", "hype", None)


def test_a_farewell_tour_ends_in_retirement(db, world):
    w, home, roster, star, _loner = world
    career.farewell(db, w, star.id, 1, _log)
    with pytest.raises(ValueError, match="already on"):
        career.farewell(db, w, star.id, 2, _log)
    show = show_service.create_show(db, w.id, home.id, "Goodbye", game_date=w.current_game_date)
    show_service.book_match(db, show.id, w.id, [star.id, roster[1].id], planned_winner_id=star.id)
    db.flush()
    simulate_show(db, show, w, _log)
    db.flush()
    career.tick(db, w, w.current_game_date, _log)
    assert not star.is_active and star.retirement_date == w.current_game_date
    assert db.query(CareerMoveDB).filter_by(wrestler_id=star.id, kind="retired").count() == 1
    with pytest.raises(ValueError, match="retired"):
        career.side_gig(db, w, star.id, "signing")


def test_view_shows_the_whole_career(db, world):
    w, _home, _roster, star, _loner = world
    v = career.view(db, w, star.id)
    assert v["booker"] == "player" and v["agent"] == "none"
    assert v["legacy"]["hall_of_fame_bar"] > 0
    assert {g["key"] for g in v["options"]["gigs"]} == set(career.GIGS)
    assert all(t["id"] != star.id for t in v["options"]["callout_targets"])


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "career.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        w, home, roster, star, _loner = _seed(db)
        ids = {"world": w.id, "fed": home.id, "star": star.id, "other": roster[1].id}
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("booker", "star", "loner", "out")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, ids, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_routes_round_trip(api):
    client, tokens, ids, sessions = api
    base = f"/game/worlds/{ids['world']}/career"
    mine = f"{base}/{ids['star']}"

    assert client.get(mine, headers=tokens["star"]).status_code == 200
    for who in ("loner", "booker", "out"):
        assert client.get(mine, headers=tokens[who]).status_code == 404

    r = client.post(f"{mine}/pitch", headers=tokens["star"], json={
        "gimmick_name": "Prime Time", "archetype": "cocky_technician", "alignment": "heel",
        "pitch": "Only wrestles in the main event."})
    assert r.status_code == 200, r.text
    assert r.json()["pending_pitch"]["gimmick_name"] == "Prime Time"
    assert client.post(f"{mine}/pitch", headers=tokens["star"], json={
        "gimmick_name": "X", "archetype": "nope", "alignment": "heel", "pitch": "y"}).status_code == 409

    assert client.get(f"{base}/pitches", headers=tokens["star"]).status_code == 404
    r = client.get(f"{base}/pitches", headers=tokens["booker"])
    assert r.status_code == 200 and len(r.json()["pitches"]) == 1
    move_id = r.json()["pitches"][0]["id"]
    r = client.put(f"{base}/pitches/{move_id}", headers=tokens["booker"], json={"approve": False, "note": "Not yet."})
    assert r.status_code == 200 and r.json()["pitches"] == []

    r = client.put(f"{mine}/agent", headers=tokens["star"], json={"agent": "steady"})
    assert r.status_code == 200 and r.json()["agent"] == "steady"
    r = client.post(f"{mine}/gigs", headers=tokens["star"], json={"gig": "podcast"})
    assert r.status_code == 200 and r.json()["side_earnings"] == 800 and r.json()["can_gig_from"]
    r = client.post(f"{mine}/posts", headers=tokens["star"], json={"text": "Watch Monday.", "tone": "hype"})
    assert r.status_code == 200 and r.json()["posted_today"]
    assert client.post(f"{mine}/work-hurt", headers=tokens["star"]).status_code == 409
    assert client.delete(f"{mine}/work-hurt", headers=tokens["star"]).status_code == 409
    assert client.post(f"{mine}/farewell", headers=tokens["star"], json={"shows": 11}).status_code == 422
    r = client.post(f"{mine}/farewell", headers=tokens["star"], json={"shows": 3})
    assert r.status_code == 200 and r.json()["farewell_shows_left"] == 3

    with sessions() as db:
        assert db.query(GameNarrativeLogDB).filter_by(event_type="farewell_tour").count() == 1
        assert db.query(CareerProfileDB).filter_by(wrestler_id=ids["star"]).one().agent == "steady"
