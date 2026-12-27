"""Return vignettes: the debut vignette run, for an injured star who has wrestled for the promotion."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import vignette_service as vs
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


def _show(db, day, rating=4.0, wrestlers=()):
    _n["i"] += 1
    i = _n["i"]
    show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"Show {i}", game_date=day,
                  show_type="weekly", is_completed=True, overall_rating=rating)
    db.add(show)
    db.flush()
    segs = []
    if wrestlers:
        m = MatchDB(id=f"m{i}", world_id="w", is_completed=True, winner_id=wrestlers[0])
        db.add(m)
        db.flush()
        seg = ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match")
        db.add(seg)
        db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=w, role="competitor") for w in wrestlers])
        db.flush()
        segs.append(seg)
    return show, segs


def _seed(db):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=False)
    db.add(fed)
    for wid in ("star", "healthy", "rookie"):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=50, morale=70))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    db.flush()
    _show(db, "2026-05-01", wrestlers=("star", "healthy"))
    star = db.get(GameWrestlerDB, "star")
    star.is_injured, star.injury_return_date = True, "2026-06-20"
    db.flush()
    return fed


def test_only_injured_wrestlers_who_have_wrestled_here_get_return_vignettes(db):
    fed = _seed(db)
    with pytest.raises(vs.VignetteError, match="isn't injured"):
        vs.start(db, fed, db.get(GameWrestlerDB, "healthy"), 2, "2026-06-01", kind="return")
    rookie = db.get(GameWrestlerDB, "rookie")
    rookie.is_injured = True
    with pytest.raises(vs.VignetteError, match="use debut vignettes"):
        vs.start(db, fed, rookie, 2, "2026-06-01", kind="return")
    with pytest.raises(vs.VignetteError, match="debut or a return"):
        vs.start(db, fed, db.get(GameWrestlerDB, "star"), 2, "2026-06-01", kind="comeback")
    listing = vs.listing(db, fed)
    assert listing["returning"] == [{"wrestler_id": "star", "name": "Star", "back_on": "2026-06-20"}]
    assert [e["wrestler_id"] for e in listing["eligible"]] == ["rookie"]


def test_the_return_cashes_in_the_anticipation(db):
    fed = _seed(db)
    star = db.get(GameWrestlerDB, "star")
    row = vs.start(db, fed, star, 3, "2026-06-01", kind="return")
    assert vs.serialize(db, row)["kind"] == "return"
    for day in ("2026-06-02", "2026-06-09"):
        show, segs = _show(db, day, rating=5.0)
        vs.on_show(db, show, fed, segs)
    assert row.anticipation == 50
    star.is_injured = False
    events = []
    show, segs = _show(db, "2026-06-23", wrestlers=("star", "healthy"))
    lines = vs.on_show(db, show, fed, segs, lambda kind, text, who, imp: events.append(kind))
    assert row.status == "returned" and row.pop_gain == 6 and star.popularity == 56
    assert lines[0].startswith("Star returned on")
    assert events == ["return"]
    assert vs.listing(db, fed)["returning"] == []


def test_debut_runs_keep_their_kind(db):
    fed = _seed(db)
    row = vs.start(db, fed, db.get(GameWrestlerDB, "rookie"), 2, "2026-06-01")
    db.flush()
    assert row.kind == "debut"
