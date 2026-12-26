"""Workload view: the 30-day window, the weekly overwork count and the injury-risk multiplier."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import workload_service as wl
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


_n = {"i": 0}


def _match(db, day, people, minutes=10, completed=True, role="competitor"):
    _n["i"] += 1
    i = _n["i"]
    show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"S{i}", game_date=day, is_completed=completed)
    m = MatchDB(id=f"m{i}", world_id="w", is_completed=completed, duration_minutes=minutes)
    db.add_all([show, m])
    db.flush()
    db.add(ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=p, role=role) for p in people])
    db.flush()


def _seed(db):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for wid, cond in (("a", 100), ("b", 50), ("c", 20)):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.upper(), condition=cond))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    db.flush()


def _row(view, wid):
    return next(r for r in view["wrestlers"] if r["wrestler_id"] == wid)


def test_window_edges(db):
    _seed(db)
    _match(db, "2026-02-01", ["a", "b"], minutes=99)   # exactly 30 days before: outside
    _match(db, "2026-02-02", ["a", "b"], minutes=12)   # 29 days before: inside
    _match(db, "2026-03-03", ["a", "b"], minutes=8)    # today
    _match(db, "2026-03-04", ["a", "b"], minutes=50)   # after today: outside
    _match(db, "2026-03-03", ["a", "b"], minutes=40, completed=False)
    _match(db, "2026-03-02", ["a"], role="manager")
    view = wl.workload(db, "f", "2026-03-03")
    assert (_row(view, "a")["matches"], _row(view, "a")["minutes"]) == (2, 20)
    assert _row(view, "a")["matches_this_week"] == 1


def test_overworked_after_three_in_a_week(db):
    _seed(db)
    for day in ("2026-02-25", "2026-02-27", "2026-03-01"):
        _match(db, day, ["a", "b"])
    _match(db, "2026-02-24", ["a", "b"])   # seven days before: not this week
    a = _row(wl.workload(db, "f", "2026-03-03"), "a")
    assert a["matches_this_week"] == 3 and a["warnings"] == ["overworked"] and a["matches"] == 4


def test_worn_wrestlers_show_the_risk_multiplier_and_sort_first(db):
    _seed(db)
    view = wl.workload(db, "f", "2026-03-03")
    assert [r["wrestler_id"] for r in view["wrestlers"]] == ["c", "b", "a"]
    assert _row(view, "c")["injury_risk"] == 2.0 and _row(view, "c")["warnings"] == ["worn"]
    assert _row(view, "b")["injury_risk"] == 1.5
    assert _row(view, "a")["injury_risk"] == 1.0 and _row(view, "a")["warnings"] == []
