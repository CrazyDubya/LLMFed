"""Card forecast: likely ratings, house and money for a booked show."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import forecast_service, viewership_service
from models.game_models import (
    Base, ChampionshipDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB,
    WorldDB, WrestlerStatsDB,
)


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


def _wrestler(db, wid, skill):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=60))
    db.add(WrestlerStatsDB(wrestler_id=wid, **{k: skill for k in (
        "power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness", "charisma",
        "psychology", "selling")}))


def _match(db, show, pos, a, b, winner=None, title=None):
    m = MatchDB(id=f"m{pos}", world_id="w", match_type="singles", winner_id=winner,
                is_title_match=bool(title), championship_id=title)
    db.add(m)
    db.flush()
    db.add(ShowSegmentDB(id=f"seg{pos}", show_id=show.id, position=pos, segment_type="match", match_id=m.id))
    db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=a, role="competitor", team=0),
                MatchParticipantDB(match_id=m.id, wrestler_id=b, role="competitor", team=1)])
    return m


def _seed(db, show_type="weekly"):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    db.add(GameFederationDB(id="f", world_id="w", name="Fed", prestige=60, momentum=55))
    for wid, skill in (("ace", 85), ("brute", 80), ("cole", 40), ("dax", 35)):
        _wrestler(db, wid, skill)
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="f", name="World", prestige=80,
                          current_holder_id="ace"))
    show = ShowDB(id="s", world_id="w", federation_id="f", name="Monday Brawl", show_type=show_type,
                  game_date="2026-06-02", capacity=5000, venue_cost=8000.0)
    db.add(show)
    db.flush()
    _match(db, show, 1, "cole", "dax")
    _match(db, show, 2, "ace", "brute", winner="ace", title="t")
    db.add(ShowSegmentDB(id="promo", show_id=show.id, position=3, segment_type="promo"))
    db.flush()
    return show


def test_each_match_gets_a_star_range_and_better_workers_rate_higher(db):
    show = _seed(db)
    fc = forecast_service.forecast(db, show)
    assert [m["wrestlers"] for m in fc["matches"]] == [["Cole", "Dax"], ["Ace", "Brute"]]
    low_card, main = fc["matches"]
    for m in fc["matches"]:
        r = m["rating"]
        assert 0.0 <= r["low"] <= r["mid"] <= r["high"] <= 5.0
    assert main["main_event"] is True and main["is_title_match"] is True
    assert main["rating"]["mid"] > low_card["rating"]["mid"]
    assert main["planned_winner"] == "Ace"
    assert fc["runs"] == forecast_service.RUNS and "estimate" in fc["note"]


def test_the_show_rating_and_money_have_ranges(db):
    show = _seed(db)
    fc = forecast_service.forecast(db, show)
    sr = fc["show_rating"]
    assert sr["low"] <= sr["mid"] <= sr["high"]
    money = fc["money"]
    assert money["attendance"]["low"] <= money["attendance"]["mid"] <= money["attendance"]["high"] <= 5000
    assert money["gate"]["low"] <= money["gate"]["mid"] <= money["gate"]["high"]
    assert money["venue_cost"] == 8000.0
    assert money["revenue"]["mid"] == round(money["gate"]["mid"] - 8000.0, 2)
    assert money["tv_rating"]["low"] <= money["tv_rating"]["mid"] <= money["tv_rating"]["high"]
    assert "ppv_buys" not in money


def test_a_ppv_forecasts_buys_and_pays_no_venue_cost(db):
    show = _seed(db, "ppv")
    money = forecast_service.forecast(db, show)["money"]
    assert money["ppv_buys"]["low"] <= money["ppv_buys"]["mid"] <= money["ppv_buys"]["high"]
    assert money["venue_cost"] == 0.0 and "tv_rating" not in money
    assert money["revenue"]["mid"] == round(money["gate"]["mid"] + money["ppv_buys"]["mid"] * 49.99, 2)


def test_the_forecast_is_repeatable_and_leaves_the_random_stream_alone(db):
    show = _seed(db)
    random.seed(1234)
    expected_next = random.random()
    random.seed(1234)
    first = forecast_service.forecast(db, show)
    assert random.random() == expected_next  # the world's stream is untouched
    assert forecast_service.forecast(db, show) == first


def test_the_forecast_writes_nothing(db):
    show = _seed(db)
    db.commit()
    forecast_service.forecast(db, show)
    assert not db.new and not db.dirty
    assert db.get(MatchDB, "m2").is_completed is not True and db.get(MatchDB, "m2").match_rating is None


def test_attendance_matches_the_shows_own_sum_without_its_swing(db):
    show = _seed(db)
    fed = db.get(GameFederationDB, "f")
    draw = viewership_service.calculate_card_draw(db, show)
    mid = forecast_service.forecast(db, show)["money"]["attendance"]["mid"]
    assert mid == viewership_service.attendance_for(db, show, fed, draw, 0.0)[0]
    lo, _, _ = viewership_service.attendance_for(db, show, fed, draw, -0.05)
    hi, _, _ = viewership_service.attendance_for(db, show, fed, draw, 0.05)
    random.seed(7)
    real, _, _ = viewership_service.calculate_attendance(db, show, fed, draw)
    assert lo <= real <= hi


def test_a_match_without_stats_is_listed_without_a_rating(db):
    show = _seed(db)
    db.add(GameWrestlerDB(id="ghost", world_id="w", name="Ghost"))
    _match(db, show, 4, "ghost", "cole")
    db.flush()
    rows = forecast_service.forecast(db, show)["matches"]
    ghost = next(r for r in rows if "Ghost" in r["wrestlers"])
    assert ghost["rating"] is None and ghost["reason"]


def test_finished_and_canceled_shows_cannot_be_forecast(db):
    show = _seed(db)
    show.is_completed = True
    with pytest.raises(forecast_service.ForecastError):
        forecast_service.forecast(db, show)
    show.is_completed, show.is_canceled = False, True
    with pytest.raises(forecast_service.ForecastError):
        forecast_service.forecast(db, show)


def test_an_empty_card_has_no_show_rating(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="Fed"))
    show = ShowDB(id="s", world_id="w", federation_id="f", name="Empty", game_date="2026-06-02")
    db.add(show)
    db.flush()
    fc = forecast_service.forecast(db, show)
    assert fc["matches"] == [] and fc["show_rating"] is None and fc["money"]["attendance"]["mid"] >= 0


# -- route ------------------------------------------------------------------

def test_the_promoter_reads_the_forecast_and_outsiders_get_nothing(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_engine(f"sqlite:///{tmp_path / 'fc.db'}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        s.commit()
    who = {"user": "u-host"}

    def override_db_sync():
        with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "FC", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid, fid = r.json()["world_id"], r.json()["federation_id"]
    with sessions() as s:
        show = ShowDB(world_id=wid, federation_id=fid, name="Test Show", game_date="2026-12-01")
        s.add(show)
        s.commit()
        show_id = show.id
    ok = client.get(f"/game/shows/{show_id}/forecast")
    assert ok.status_code == 200, ok.text
    assert ok.json()["show_id"] == show_id
    who["user"] = "u-out"
    assert client.get(f"/game/shows/{show_id}/forecast").status_code == 404
    who["user"] = "u-host"
    with sessions() as s:
        s.get(ShowDB, show_id).is_completed = True
        s.commit()
    assert client.get(f"/game/shows/{show_id}/forecast").status_code == 409
    assert client.get("/game/shows/nope/forecast").status_code == 404
    client.close()
    engine.dispose()
