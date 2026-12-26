"""League seasons: a table for the player-run promotions in a shared world, and a champion on Dec 31."""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import league_season_service as league
from models.db_models import Base
from models.game_models import (
    FinanceWeekDB, GameFederationDB, PlayerDB, SeasonChallengeDB, ShowDB, UserDB, WorldDB, WorldNewsDB,
)


def _session(shared=True, players=("a", "b", "c")):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(WorldDB(id="w", name="League", current_game_date="2027-06-01", is_multiplayer=shared))
    for fid, name in (("a", "Apex"), ("b", "Burning Ring"), ("c", "Coastal"), ("ai", "Machine")):
        db.add(GameFederationDB(id=fid, world_id="w", name=name, short_name=fid.upper(), is_npc=fid == "ai",
                                budget=100_000))
    db.flush()
    for fid in players:
        db.add(UserDB(id=f"u-{fid}", username=f"u-{fid}", email=f"{fid}@example.test", password_hash="x"))
        db.flush()
        db.add(PlayerDB(user_id=f"u-{fid}", world_id="w", player_type="promoter", federation_id=fid))
    db.flush()
    return engine, db


def _money(db, fid, net, week="2027-03-07"):
    db.add(FinanceWeekDB(world_id="w", federation_id=fid, week_ending=week, lines={}, net=net))


def _show(db, fid, rating, date="2027-04-01"):
    db.add(ShowDB(world_id="w", federation_id=fid, name=f"{fid} show", show_type="weekly_tv", venue="Hall",
                  game_date=date, is_completed=True, overall_rating=rating))


def _trophy(db, fid, n=1, year=2027):
    for i in range(n):
        db.add(SeasonChallengeDB(world_id="w", federation_id=fid, year=year, key=f"k{i}", status="completed",
                                 picked_date=f"{year}-01-02"))


def test_table_ranks_each_category_and_hides_money():
    engine, db = _session()
    _money(db, "a", 50_000)
    _money(db, "b", 20_000)
    _money(db, "c", -5_000)
    _money(db, "c", 90_000, week="2026-12-27")  # last year doesn't count
    _show(db, "a", 2.5)
    _show(db, "b", 3.5)
    _show(db, "c", 3.0)
    _trophy(db, "b", 2)
    _trophy(db, "a", 1)
    db.flush()
    view = league.standings(db, db.get(WorldDB, "w"))
    assert view["league"] is True and view["year"] == 2027
    rows = {r["federation_id"]: r for r in view["table"]}
    # a: revenue 2, ratings 0, trophies 1 = 3; b: 1 + 2 + 2 = 5; c: 0 + 1 + 0 = 1
    assert [r["federation_id"] for r in view["table"]] == ["b", "a", "c"]
    assert rows["b"]["points"] == 5 and rows["a"]["points"] == 3 and rows["c"]["points"] == 1
    assert rows["a"]["revenue_rank"] == 1 and rows["c"]["revenue_rank"] == 3
    assert rows["b"]["average_rating"] == 3.5 and rows["b"]["trophies"] == 2
    assert "ai" not in rows
    for r in view["table"]:
        assert not any("net" in k or "revenue" == k for k in r)
    engine.dispose()


def test_ties_share_points_and_ratings_break_them():
    engine, db = _session(players=("a", "b"))
    _show(db, "a", 3.0)
    _show(db, "b", 3.0)
    db.flush()
    view = league.standings(db, db.get(WorldDB, "w"))
    assert [r["points"] for r in view["table"]] == [1.5, 1.5]
    assert [r["name"] for r in view["table"]] == ["Apex", "Burning Ring"]
    _show(db, "b", 4.0, date="2027-05-01")
    db.flush()
    view = league.standings(db, db.get(WorldDB, "w"))
    assert view["table"][0]["federation_id"] == "b"
    assert view["table"][0]["points"] == 2.0
    engine.dispose()


def test_no_league_outside_a_shared_world_or_with_one_player():
    engine, db = _session(shared=False)
    assert league.standings(db, db.get(WorldDB, "w"))["league"] is False
    engine.dispose()
    engine, db = _session(players=("a",))
    view = league.standings(db, db.get(WorldDB, "w"))
    assert view["league"] is False and view["table"] == []
    assert league.tick(db, db.get(WorldDB, "w"), "2027-12-31") is None
    engine.dispose()


def test_dec_31_crowns_the_champion_once_with_news():
    engine, db = _session()
    _show(db, "c", 4.5)
    _trophy(db, "c", 1)
    _money(db, "c", 10_000)
    db.flush()
    world = db.get(WorldDB, "w")
    logged = []
    assert league.tick(db, world, "2027-12-30") is None
    champ = league.tick(db, world, "2027-12-31", log_event=lambda *a: logged.append(a))
    assert champ["federation_id"] == "c" and champ["points"] == 6
    assert league.tick(db, world, "2027-12-31") is None
    news = db.query(WorldNewsDB).filter_by(category="league").all()
    assert len(news) == 1 and news[0].headline.startswith("LEAGUE CHAMPION: Coastal")
    assert len(logged) == 1
    view = league.standings(db, world, 2027)
    assert view["champion"]["name"] == "Coastal"
    assert view["past_champions"] == [{"year": 2027, "federation_id": "c", "name": "Coastal", "points": 6}]
    engine.dispose()
