"""Milestones: round-number matches, wins and years with a promotion, each announced once."""

from game_service import milestone_service as ms
from models.game_models import (
    CareerHighlightDB, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, WorldNewsDB,
)
from tests.test_incidents import db  # noqa: F401  (pytest fixture)


def _wrestler(db, wid="ace", start="2026-01-01", fed="home"):  # noqa: F811
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title()))
    db.flush()
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                      salary_weekly=1000, start_date=start, end_date="2031-12-31"))
    db.flush()


def _history(db, wid, matches, wins):  # noqa: F811
    for i in range(matches):
        db.add(MatchDB(id=f"h-{wid}-{i}", world_id="w", is_completed=True))
        db.flush()
        db.add(MatchParticipantDB(match_id=f"h-{wid}-{i}", wrestler_id=wid, role="competitor", team=0,
                                  is_winner=i < wins))
    db.flush()


def _show(db, date, wid="ace", fed="home", sid="s"):  # noqa: F811
    show = ShowDB(id=sid, world_id="w", federation_id=fed, name="Weekly", show_type="weekly", game_date=date,
                  capacity=1000, is_completed=True)
    db.add(show)
    db.add(MatchDB(id=f"m-{sid}", world_id="w", is_completed=True))
    db.flush()
    seg = ShowSegmentDB(show_id=sid, position=1, segment_type="match", match_id=f"m-{sid}")
    db.add(seg)
    db.add(MatchParticipantDB(match_id=f"m-{sid}", wrestler_id=wid, role="competitor", team=0, is_winner=True))
    db.flush()
    return show, [seg]


def _fed(db, fid="home"):  # noqa: F811
    return db.get(GameFederationDB, fid)


def test_ordinals():
    assert [ms._ordinal(n) for n in (1, 2, 3, 11, 12, 13, 21, 100, 1000)] == \
        ["1st", "2nd", "3rd", "11th", "12th", "13th", "21st", "100th", "1,000th"]


def test_hundredth_match_and_fiftieth_win_fire_once(db):  # noqa: F811
    _wrestler(db)
    _history(db, "ace", 99, 49)
    show, segs = _show(db, "2026-06-01")
    lines = ms.on_show(db, show, _fed(db), segs)
    assert lines == ["Ace wrestles their 100th match.", "Ace picks up their 50th win."]
    heads = [n.headline for n in db.query(WorldNewsDB).filter_by(category="milestone")]
    assert heads == ["MILESTONE: Ace wrestles their 100th match", "MILESTONE: Ace picks up their 50th win"]
    assert {h.highlight_type for h in db.query(CareerHighlightDB)} == {"ms_matches_100", "ms_wins_50"}
    show2, segs2 = _show(db, "2026-06-08", sid="s2")
    assert ms.on_show(db, show2, _fed(db), segs2) == []


def test_five_years_with_the_promotion(db):  # noqa: F811
    _wrestler(db, start="2021-06-02")
    show, segs = _show(db, "2026-06-01")
    assert ms.on_show(db, show, _fed(db), segs) == []          # one day short
    show2, segs2 = _show(db, "2026-06-03", sid="s2")
    assert ms.on_show(db, show2, _fed(db), segs2) == ["Ace marks 5 years with Home."]


def test_tenure_counts_back_through_renewals(db):  # noqa: F811
    _wrestler(db, start="2025-01-01")
    db.add(ContractDB(id="old", world_id="w", federation_id="home", wrestler_id="ace", status="expired",
                      salary_weekly=900, start_date="2019-01-01", end_date="2025-01-01"))
    db.add(ContractDB(id="gap", world_id="w", federation_id="home", wrestler_id="ace", status="expired",
                      salary_weekly=900, start_date="2010-01-01", end_date="2012-01-01"))
    db.flush()
    assert ms.tenure_years(db, "ace", "home", "2026-06-01") == 7


def test_ai_promotions_are_left_alone(db):  # noqa: F811
    _wrestler(db, fed="ai")
    _history(db, "ace", 99, 0)
    show, segs = _show(db, "2026-06-01", fed="ai")
    assert ms.on_show(db, show, _fed(db, "ai"), segs) == []
