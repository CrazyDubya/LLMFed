"""Form guide: last five results and average stars per wrestler."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import form_service
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _seed(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for wid in ("a", "b", "c"):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.upper()))
    db.add_all([ContractDB(world_id="w", federation_id="f", wrestler_id=w, start_date="2026-01-01") for w in "ab"])
    db.flush()


def _match(db, i, day, winner, rating=3.0, done=True, people=("a", "b")):
    db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"S{i}", game_date=day, is_completed=done))
    db.add(MatchDB(id=f"m{i}", world_id="w", is_completed=done, match_rating=rating))
    db.flush()
    db.add(ShowSegmentDB(show_id=f"s{i}", match_id=f"m{i}", position=1, segment_type="match"))
    db.add_all(MatchParticipantDB(match_id=f"m{i}", wrestler_id=p, is_winner=(p == winner)) for p in people)
    db.flush()


def test_last_five_newest_first_with_draws_and_average(db):
    _seed(db)
    for i, (day, winner, rating) in enumerate([("2026-01-01", "a", 2.0), ("2026-01-08", "b", 3.0),
                                               ("2026-01-15", None, None), ("2026-01-22", "a", 4.0),
                                               ("2026-01-29", "a", 3.5), ("2026-02-05", "b", 2.5)]):
        _match(db, i, day, winner, rating)
    form = form_service.federation_form(db, "f")["form"]
    assert form["a"]["results"] == ["L", "W", "W", "D", "L"]
    assert form["a"]["average"] == round((2.5 + 3.5 + 4.0 + 3.0) / 4, 2)
    assert form["b"]["results"] == ["W", "L", "L", "D", "W"]


def test_unplayed_shows_and_managers_do_not_count(db):
    _seed(db)
    _match(db, 1, "2026-01-01", "a")
    _match(db, 2, "2026-01-08", "b", done=False)
    db.add(MatchParticipantDB(match_id="m1", wrestler_id="c", role="manager"))
    db.flush()
    form = form_service.form_for(db, ["a", "c"])
    assert form["a"]["results"] == ["W"] and form["c"] == {"results": [], "average": None}


def test_only_the_roster_is_listed(db):
    _seed(db)
    assert set(form_service.federation_form(db, "f")["form"]) == {"a", "b"}
