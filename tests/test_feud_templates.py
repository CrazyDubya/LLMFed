"""Feud templates laid out on the calendar."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import feud_story
from game_service import feud_template_service as fts
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, PPVEventDB, ShowDB, StorylineDB, WorldDB,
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


def _seed(db, weekly=6, ppv="2026-03-08"):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-02-01"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for wid, name in (("a", "Ace"), ("b", "Brute"), ("x", "Out")):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=name))
    db.add_all([ContractDB(world_id="w", federation_id="f", wrestler_id=w, start_date="2026-01-01") for w in "ab"])
    for i in range(weekly):
        db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"Weekly {i}",
                      game_date=f"2026-02-{1 + 7 * i:02d}" if 1 + 7 * i <= 28 else f"2026-03-{1 + 7 * i - 28:02d}"))
    db.add(ShowDB(id="old", world_id="w", federation_id="f", name="Old", game_date="2026-01-25", is_completed=True))
    if ppv:
        db.add(PPVEventDB(world_id="w", federation_id="f", name="Spring Slam", scheduled_date=ppv))
        db.add(PPVEventDB(world_id="w", federation_id="f", name="Too Soon", scheduled_date="2026-02-05"))
    db.flush()
    return db.get(WorldDB, "w"), db.get(GameFederationDB, "f")


def test_beats_spread_over_shows_before_the_next_ppv(db):
    world, fed = _seed(db)
    p = fts.plan(db, world, fed, "revenge", "a", "b")
    assert p["destination"] == {"name": "Spring Slam", "date": "2026-03-08"}
    assert [b["title"] for b in p["beats"]][0] == "Brute jumps Ace from behind"
    dates = [b["date"] for b in p["beats"]]
    assert dates[-1] == "2026-03-08" and all(d < "2026-03-08" for d in dates[:-1])
    assert dates[:-1] == sorted(dates[:-1]) and len(set(dates[:-1])) == 4


def test_too_few_shows_leaves_beats_without_a_date(db):
    world, fed = _seed(db, weekly=2)
    beats = fts.plan(db, world, fed, "underdog", "a", "b")["beats"]
    assert len(beats) == 6 and sum(1 for b in beats[:-1] if b["date"] is None) == 3


def test_no_ppv_means_no_destination(db):
    world, fed = _seed(db, ppv=None)
    p = fts.plan(db, world, fed, "jealousy", "a", "b")
    assert p["destination"] is None and p["beats"][-1]["date"] is None and len(p["beats"]) == 4


@pytest.mark.parametrize("kind,a,b", [("romance", "a", "b"), ("revenge", "a", "a"), ("revenge", "a", "x")])
def test_refusals(db, kind, a, b):
    world, fed = _seed(db)
    with pytest.raises(fts.TemplateError):
        fts.plan(db, world, fed, kind, a, b)


def test_starting_saves_the_plan_on_the_feud_page(db):
    world, fed = _seed(db)
    out = fts.start(db, world, fed, "betrayal", "a", "b")
    sl = db.get(StorylineDB, out["storyline_id"])
    assert sl.name == "Broken Trust" and sl.storyline_type == "feud"
    story = feud_story.story(db, sl)
    assert story["plan"]["kind"] == "betrayal" and story["plan"]["beats"][1]["title"] == "Brute turns on Ace"
