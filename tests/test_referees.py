"""Referees: rosters per promotion, assignment per match, and their effect on the odds."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core_engine import referees
from core_engine.match_engine import ManagerContext, MatchParticipantState, MatchSimulator
from game_service import referee_service as rs
from models.game_models import Base, GameFederationDB, MatchDB, ShowDB, WorldDB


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
    db.add_all([GameFederationDB(id="f", world_id="w", name="F"), GameFederationDB(id="g", world_id="w", name="G")])
    db.flush()
    return db.get(GameFederationDB, "f")


def test_roster_has_six_to_ten_refs_with_every_trait_and_is_stable(db):
    fed = _seed(db)
    refs = rs.ensure_roster(db, fed)
    assert rs.MIN_REFS <= len(refs) <= rs.MAX_REFS
    assert {r.trait for r in refs} == set(referees.TRAITS)
    assert len({r.name for r in refs}) == len(refs)
    assert [r.id for r in rs.ensure_roster(db, fed)] == [r.id for r in refs]   # made once
    other = rs.ensure_roster(db, db.get(GameFederationDB, "g"))
    assert not {r.name for r in refs} & {r.name for r in other}   # no two refs share a name in a world


def test_a_match_gets_a_referee_once_and_keeps_them(db):
    fed = _seed(db)
    show = ShowDB(id="s", world_id="w", federation_id="f", name="S", game_date="2026-03-01")
    m = MatchDB(id="m1", world_id="w")
    db.add_all([show, m])
    db.flush()
    ref = rs.for_match(db, m, show)
    assert ref is not None and m.referee_id == ref.id
    assert rs.for_match(db, m, show).id == ref.id
    assert rs.for_match(db, MatchDB(id="loose", world_id="w"), None) is None
    listing = rs.listing(db, fed)
    assert any(r["id"] == ref.id for r in listing["referees"])
    assert all(r["label"] for r in listing["referees"])


def test_an_inactive_referee_is_replaced(db):
    _seed(db)
    show = ShowDB(id="s", world_id="w", federation_id="f", name="S", game_date="2026-03-01")
    m = MatchDB(id="m1", world_id="w")
    db.add_all([show, m])
    db.flush()
    first = rs.for_match(db, m, show)
    first.is_active = False
    assert rs.for_match(db, m, show).id != first.id


def _sim_counts(trait, runs=150):
    """Near-falls, caught interference and DQs over many seeded matches."""
    near = caught = dqs = 0
    for seed in range(runs):
        random.seed(seed)
        stats = {k: 60 for k in ("power", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
                                 "speed", "charisma", "psychology", "selling")}
        a = MatchParticipantState(wrestler_id="a", name="A", health=100, stats=dict(stats))
        b = MatchParticipantState(wrestler_id="b", name="B", health=100, stats=dict(stats))
        mgr = ManagerContext(manager_id="m", manager_name="Mgr", client_wrestler_id="a", interference_skill=100,
                             cunning=100)
        result = MatchSimulator(planned_winner_id="a", card_position="main_event", managers=[mgr],
                                referee_trait=trait).simulate([a, b])
        near += sum(1 for s in result.spots if s.is_near_fall)
        caught += sum(1 for s in result.spots if s.move_type == "interference" and s.move_name != "Manager Interference")
        dqs += int(result.finish_type == "disqualification")
    return near, caught, dqs


def test_trait_effects_on_seeded_runs():
    base = _sim_counts(None)
    strict, lenient, slow = _sim_counts("strict"), _sim_counts("lenient"), _sim_counts("slow_count")
    assert slow[0] > base[0]                    # a slow count gives more near-falls
    assert strict[1] > base[1] > lenient[1]     # strict refs catch more interference, lenient ones less
    assert strict[2] > lenient[2]               # and strict ones throw out more matches


def test_no_referee_changes_nothing():
    assert referees.multipliers(None) == {"near_fall": 1.0, "catch": 1.0, "dq": 1.0}
    assert referees.scaled(0.9, 2.0) == 0.95
