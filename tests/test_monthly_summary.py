"""Monthly world summary: last month's results, title changes and signings, and nothing private."""

import json

from game_service import monthly_summary_service as monthly
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, WorldDB, WorldNewsDB,
)
from tests.test_incidents import db  # noqa: F401  (pytest fixture)


def _show(db, sid, date, rating, fed="home", match_rating=None, people=()):  # noqa: F811
    db.add(ShowDB(id=sid, world_id="w", federation_id=fed, name=sid.title(), show_type="weekly",
                  game_date=date, capacity=1000, is_completed=True, overall_rating=rating, gate_revenue=99999.0))
    if match_rating is not None:
        db.add(MatchDB(id=f"m-{sid}", world_id="w", is_completed=True, match_rating=match_rating))
        db.flush()
        db.add(ShowSegmentDB(show_id=sid, position=1, segment_type="match", match_id=f"m-{sid}"))
        for i, wid in enumerate(people):
            db.add(MatchParticipantDB(match_id=f"m-{sid}", wrestler_id=wid, role="competitor", team=i))
    db.flush()


def _wrestler(db, wid):  # noqa: F811
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title()))
    db.flush()


def _contract(db, cid, wid, fed, start, end, status="active"):  # noqa: F811
    db.add(ContractDB(id=cid, world_id="w", federation_id=fed, wrestler_id=wid, status=status,
                      salary_weekly=4321.0, start_date=start, end_date=end))
    db.flush()


def _setup(db):  # noqa: F811
    for wid in ("ace", "brute", "cole", "dax"):
        _wrestler(db, wid)
    _show(db, "early", "2026-03-30", 4.9)
    _show(db, "good", "2026-04-04", 3.6, match_rating=4.25, people=("ace", "brute"))
    _show(db, "great", "2026-04-11", 4.2, fed="away", match_rating=3.5, people=("cole", "dax"))
    _show(db, "meh", "2026-04-18", 2.1)
    _show(db, "late", "2026-05-01", 5.0)
    db.add(ChampionshipDB(id="t", world_id="w", federation_id="home", name="World Title"))
    db.flush()
    db.add(ChampionshipHistoryDB(championship_id="t", wrestler_id="ace", reign_start="2026-04-04"))
    _contract(db, "new", "cole", "home", "2026-04-10", "2027-04-10")
    _contract(db, "old", "dax", "away", "2025-04-15", "2026-04-15", status="expired")
    _contract(db, "renew", "dax", "away", "2026-04-15", "2027-04-15")
    db.flush()


def test_summary_of_a_month(db):  # noqa: F811
    _setup(db)
    s = monthly.summary(db, db.get(WorldDB, "w"), "2026-04")
    assert s["shows"] == 3
    assert [x["name"] for x in s["top_shows"]] == ["Great", "Good", "Meh"]
    assert s["best_match"]["wrestlers"] == ["Ace", "Brute"] and s["best_match"]["rating"] == 4.25
    assert [(c["new_champion"], c["title"]) for c in s["title_changes"]] == [("Ace", "World Title")]
    assert [(x["wrestler"], x["federation"]) for x in s["signings"]] == [("Cole", "Home")]   # a renewal isn't news


def test_nothing_private_goes_in(db):  # noqa: F811
    _setup(db)
    blob = json.dumps(monthly.summary(db, db.get(WorldDB, "w"), "2026-04"))
    for private in ("4321", "99999", "salary", "gate", "budget"):
        assert private not in blob


def test_news_on_the_first_once(db):  # noqa: F811
    _setup(db)
    world = db.get(WorldDB, "w")
    assert monthly.tick(db, world, "2026-05-02") is None
    news = monthly.tick(db, world, "2026-05-01")
    assert news.headline == "THE MONTH IN WRESTLING: April 2026"
    assert "Show of the month: Away's Great (4.2 stars)." in news.body
    assert "New champions: Ace (World Title)." in news.body and "Signings: Cole to Home." in news.body
    assert monthly.tick(db, world, "2026-05-01") is None
    assert db.query(WorldNewsDB).filter_by(category="monthly").count() == 1


def test_quiet_month_posts_nothing(db):  # noqa: F811
    assert monthly.tick(db, db.get(WorldDB, "w"), "2026-02-01") is None


def test_previous_month():
    assert monthly.previous_month("2026-01-01") == "2025-12"
    assert monthly.previous_month("2026-03-15") == "2026-02"
