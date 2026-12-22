"""Feud of the month: heat plus match quality, named once on the 1st, with a small popularity bump."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import feud_of_month_service as fotm, monthly_summary_service as monthly
from models.game_models import (
    Base, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, StorylineDB,
    StorylineParticipantDB, WorldDB, WorldNewsDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(WorldDB(id="w", name="W", current_game_date="2026-05-01", world_config={}))
    session.add(GameFederationDB(id="f", world_id="w", name="Summit"))
    for wid in ("ace", "brute", "cole", "dax"):
        session.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=50))
    session.add(ShowDB(id="s", world_id="w", federation_id="f", name="April Show", game_date="2026-04-10",
                       is_completed=True, overall_rating=3.0))
    session.flush()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _feud(db, sid, a, b, heat, start="2026-03-01", end=None):
    db.add(StorylineDB(id=sid, world_id="w", federation_id="f", name=f"{a.title()} vs {b.title()}",
                       storyline_type="feud", status="active", heat=heat, start_date=start, end_date=end))
    db.flush()
    db.add_all([StorylineParticipantDB(storyline_id=sid, wrestler_id=a, role="protagonist"),
                StorylineParticipantDB(storyline_id=sid, wrestler_id=b, role="antagonist")])
    db.flush()


def _match(db, mid, a, b, rating, pos):
    db.add(MatchDB(id=mid, world_id="w", match_type="singles", is_completed=True, match_rating=rating))
    db.flush()
    db.add(ShowSegmentDB(show_id="s", match_id=mid, position=pos, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=mid, wrestler_id=w, role="competitor") for w in (a, b)])
    db.flush()


def test_heat_and_match_quality_pick_the_feud(db):
    _feud(db, "hot", "ace", "brute", 80)      # 80 + 10 x 2.0 = 100
    _feud(db, "good", "cole", "dax", 60)      # 60 + 10 x 4.5 = 105
    _feud(db, "idle", "ace", "dax", 99)       # no match between them
    _match(db, "m1", "ace", "brute", 2.0, 1)
    _match(db, "m2", "cole", "dax", 4.5, 2)
    best = fotm.pick(db, db.get(WorldDB, "w"), "2026-04-01", "2026-04-30")
    assert best["storyline_id"] == "good" and best["average_rating"] == 4.5 and best["wrestlers"] == ["Cole", "Dax"]


def test_a_feud_that_ended_before_the_month_is_out(db):
    _feud(db, "old", "ace", "brute", 90, end="2026-03-20")
    _match(db, "m1", "ace", "brute", 4.0, 1)
    assert fotm.pick(db, db.get(WorldDB, "w"), "2026-04-01", "2026-04-30") is None


def test_named_once_on_the_first_with_news_pop_and_summary(db):
    _feud(db, "hot", "ace", "brute", 70)
    _match(db, "m1", "ace", "brute", 3.5, 1)
    world = db.get(WorldDB, "w")
    assert fotm.tick(db, world, "2026-04-30") is None
    chosen = fotm.tick(db, world, "2026-05-01")
    assert chosen["name"] == "Ace vs Brute"
    assert fotm.tick(db, world, "2026-05-01") is None
    assert db.get(GameWrestlerDB, "ace").popularity == 52 and db.get(GameWrestlerDB, "cole").popularity == 50
    news = db.query(WorldNewsDB).filter_by(category="feud_of_the_month").one()
    assert news.headline == "FEUD OF THE MONTH: Ace vs Brute"
    s = monthly.summary(db, world, "2026-04")
    assert s["feud_of_the_month"]["storyline_id"] == "hot"
    assert "Feud of the month: Ace vs Brute (Ace and Brute)." in monthly.text(s)


def test_no_feud_no_award(db):
    assert fotm.tick(db, db.get(WorldDB, "w"), "2026-05-01") is None
    assert monthly.summary(db, db.get(WorldDB, "w"), "2026-04")["feud_of_the_month"] is None
