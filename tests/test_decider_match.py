"""A one-all singles series makes the third meeting a decider, once."""

import uuid

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core_engine import crowd
from models.db_models import Base
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    s = sessionmaker(bind=engine)()
    s.add(WorldDB(id="w1", name="W", current_game_date="2026-03-01"))
    s.add(GameFederationDB(id="f1", world_id="w1", name="Fed", is_npc=True))
    s.flush()
    yield s
    s.close()
    engine.dispose()


def _w(db, name):
    w = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=name, popularity=50, alignment="face")
    db.add(w)
    db.flush()
    return w


def _match(db, people, *, winner=None, date="2026-03-01", completed=True):
    show = ShowDB(world_id="w1", federation_id="f1", name=f"Show {date}", game_date=date)
    db.add(show)
    db.flush()
    m = MatchDB(world_id="w1", is_completed=completed, winner_id=winner.id if winner else None)
    db.add(m)
    db.flush()
    db.add(ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=p.id, role="competitor") for p in people])
    db.flush()
    return m, show


def _read(db, m, show, a, b):
    return crowd.read(db, m, [a, b], show, is_main_event=False, game_date="2026-03-01")


def test_series_tally_counts_only_this_singles_pairing(db):
    a, b, c = _w(db, "A"), _w(db, "B"), _w(db, "C")
    _match(db, [a, b], winner=a, date="2026-01-01")
    _match(db, [a, b], winner=None, date="2026-01-05")
    _match(db, [a, b, c], winner=b, date="2026-01-08")   # a triple threat is not part of the series
    _match(db, [a, b], winner=b, date="2026-01-09", completed=False)
    m, _ = _match(db, [a, b], completed=False)
    tally = crowd.series_tally(db, m, [a.id, b.id])
    assert tally == {"meetings": 2, "wins": {a.id: 1, b.id: 0}, "draws": 1}


def test_one_all_makes_a_decider_that_waives_the_repeat_cooling(db):
    a, b = _w(db, "Ace"), _w(db, "Blaze")
    _match(db, [a, b], winner=a, date="2026-02-10")
    _match(db, [a, b], winner=b, date="2026-02-20")
    m, show = _match(db, [a, b], completed=False)
    read = _read(db, m, show, a, b)
    assert read.decider is True and read.repeat_count == 2
    assert read.heat_delta == crowd.DECIDER_HEAT and read.rating_delta == crowd.DECIDER_RATING
    assert "Tonight decides it." in read.notes[-1]
    assert read.reaction == "pop"


def test_bonus_only_once_and_later_repeats_cool_as_before(db):
    a, b = _w(db, "Ace"), _w(db, "Blaze")
    _match(db, [a, b], winner=a, date="2026-02-10")
    _match(db, [a, b], winner=b, date="2026-02-20")
    _match(db, [a, b], winner=a, date="2026-02-25")      # the decider, played
    m, show = _match(db, [a, b], completed=False)
    read = _read(db, m, show, a, b)
    assert read.decider is False
    assert read.repeat_count == 3 and read.reaction == "silence"


def test_two_nil_or_a_draw_is_not_a_decider(db):
    a, b = _w(db, "Ace"), _w(db, "Blaze")
    _match(db, [a, b], winner=a, date="2026-01-10")
    _match(db, [a, b], winner=a, date="2026-01-20")
    m, show = _match(db, [a, b], completed=False)
    assert _read(db, m, show, a, b).decider is False
    c, d = _w(db, "C"), _w(db, "D")
    _match(db, [c, d], winner=c, date="2026-01-10")
    _match(db, [c, d], winner=None, date="2026-01-20")
    m2, show2 = _match(db, [c, d], completed=False)
    assert _read(db, m2, show2, c, d).decider is False


def test_forecast_labels_the_decider(db):
    from game_service import forecast_service
    a, b = _w(db, "Ace"), _w(db, "Blaze")
    _match(db, [a, b], winner=a, date="2026-02-10")
    _match(db, [a, b], winner=b, date="2026-02-20")
    m, show = _match(db, [a, b], completed=False)
    seg = db.query(ShowSegmentDB).filter_by(match_id=m.id).one()
    entry = forecast_service._match_forecast(db, show, seg, m, False)
    assert entry["decider"] is True
