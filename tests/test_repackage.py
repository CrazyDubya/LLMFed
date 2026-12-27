"""Repackaging a wrestler."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import repackage_service as rp
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, GimmickHistoryDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, WorldDB,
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
    db.add(WorldDB(id="w", name="W", current_game_date="2026-03-01"))
    db.add(GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=False))
    db.add(GameWrestlerDB(id="a", world_id="w", name="Ace", popularity=80, alignment="face"))
    db.add(GameWrestlerDB(id="b", world_id="w", name="Brute", popularity=20))
    db.add(GameWrestlerDB(id="x", world_id="w", name="Outsider"))
    db.add_all([ContractDB(world_id="w", federation_id="f", wrestler_id=w, start_date="2026-01-01") for w in "ab"])
    db.add(GimmickHistoryDB(wrestler_id="a", gimmick_name="Ace", archetype="underdog_face", is_active=True))
    db.flush()
    return db.get(WorldDB, "w"), db.get(GameFederationDB, "f")


def test_new_name_and_alignment_keep_the_old_name_in_history(db):
    world, fed = _seed(db)
    events = []
    out = rp.repackage(db, world, fed, db.get(GameWrestlerDB, "a"), name="  The   Reaper ", alignment="heel",
                       archetype=None, log_event=lambda *a, **k: events.append(a))
    w = db.get(GameWrestlerDB, "a")
    assert (w.name, w.alignment, w.popularity) == ("The Reaper", "heel", 71)
    assert out["archetype"] == "monster_heel" and out["old_name"] == "Ace"
    gimmicks = {g.gimmick_name: g for g in db.query(GimmickHistoryDB).filter_by(wrestler_id="a")}
    assert gimmicks["Ace"].is_active is False and gimmicks["Ace"].end_date == "2026-03-01"
    assert gimmicks["The Reaper"].is_active and gimmicks["The Reaper"].visual_identity == {"fresh_start": "pending"}
    assert events and "Ace is now The Reaper" in events[0][1]


def test_low_popularity_drifts_up_toward_the_middle(db):
    world, fed = _seed(db)
    rp.repackage(db, world, fed, db.get(GameWrestlerDB, "b"), name=None, alignment="face", archetype="patriot")
    assert db.get(GameWrestlerDB, "b").popularity == 29


@pytest.mark.parametrize("kwargs,wid", [
    ({"name": "Brute", "alignment": "heel", "archetype": None}, "a"),
    ({"name": "New", "alignment": "evil", "archetype": None}, "a"),
    ({"name": "New", "alignment": "heel", "archetype": "wizard"}, "a"),
    ({"name": "New", "alignment": "heel", "archetype": None}, "x"),
    ({"name": "x" * 61, "alignment": "heel", "archetype": None}, "a"),
])
def test_refusals(db, kwargs, wid):
    world, fed = _seed(db)
    with pytest.raises(rp.RepackageError):
        rp.repackage(db, world, fed, db.get(GameWrestlerDB, wid), **kwargs)


def test_once_in_ninety_days(db):
    world, fed = _seed(db)
    rp.repackage(db, world, fed, db.get(GameWrestlerDB, "a"), name="Reaper", alignment="heel", archetype=None)
    world.current_game_date = "2026-04-01"
    with pytest.raises(rp.RepackageError, match="wait 59 more"):
        rp.repackage(db, world, fed, db.get(GameWrestlerDB, "a"), name="Ace", alignment="face", archetype=None)
    world.current_game_date = "2026-06-01"
    rp.repackage(db, world, fed, db.get(GameWrestlerDB, "a"), name="Ace", alignment="face", archetype=None)


def test_first_match_after_gives_the_fresh_start_once(db):
    world, fed = _seed(db)
    rp.repackage(db, world, fed, db.get(GameWrestlerDB, "a"), name="Reaper", alignment="heel", archetype=None)
    pop = db.get(GameWrestlerDB, "a").popularity

    def show(i):
        db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name="S", game_date="2026-03-08", is_completed=True))
        db.add(MatchDB(id=f"m{i}", world_id="w", is_completed=True))
        db.flush()
        seg = ShowSegmentDB(show_id=f"s{i}", match_id=f"m{i}", position=1, segment_type="match")
        db.add(seg)
        db.add_all(MatchParticipantDB(match_id=f"m{i}", wrestler_id=w) for w in "ab")
        db.flush()
        return rp.on_show(db, db.get(ShowDB, f"s{i}"), fed, [seg])

    assert show(1) == [f"The crowd took to the new Reaper (+{rp.FRESH_START_POP} popularity)."]
    assert db.get(GameWrestlerDB, "a").popularity == pop + rp.FRESH_START_POP
    assert show(2) == []
