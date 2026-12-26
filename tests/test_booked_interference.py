"""Booked interference: a planned run-in the referee can catch."""

import random

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core_engine.match_engine import ManagerContext, MatchParticipantState, MatchSimulator
from game_service import interference_service as isvc
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, WorldDB,
)
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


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
    for wid in ("a", "b", "pal", "hurt", "free"):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), is_injured=wid == "hurt"))
    for wid in ("a", "b", "pal", "hurt"):
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    m = MatchDB(id="m", world_id="w")
    db.add(m)
    db.flush()
    db.add_all([MatchParticipantDB(match_id="m", wrestler_id=w, role="competitor") for w in ("a", "b")])
    db.flush()
    return m


def test_booking_rules(db):
    m = _seed(db)
    for helper, helps, msg in (("a", "b", "in the match"), ("pal", "pal", "help someone in the match"),
                               ("free", "a", "isn't on your roster"), ("hurt", "a", "is injured")):
        with pytest.raises(isvc.InterferenceError, match=msg):
            isvc.attach(db, m, "f", helper, helps)
    assert isvc.attach(db, m, "f", "pal", "a") == {"helper_id": "pal", "helps_id": "a"}
    ctx = isvc.context(db, m)
    assert ctx.booked and ctx.client_wrestler_id == "a" and ctx.manager_name == "Pal"


def _state(wid):
    stats = {k: 60 for k in ("power", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
                             "speed", "charisma", "psychology", "selling")}
    return MatchParticipantState(wrestler_id=wid, name=wid.upper(), health=100, stats=stats)


def _run(seed, booked, trait=None):
    random.seed(seed)
    mgrs = [ManagerContext(manager_id="pal", manager_name="Pal", client_wrestler_id="a", booked=True)] if booked else []
    return MatchSimulator(card_position="main_event", managers=mgrs, referee_trait=trait).simulate(
        [_state("a"), _state("b")])


def test_the_run_in_always_comes_and_is_caught_some_of_the_time():
    outcomes = {"Run-in": 0, "Ejected": 0, "Disqualification": 0}
    for seed in range(200):
        spots = [s for s in _run(seed, True).spots if s.move_type == "interference"]
        assert len(spots) == 1
        outcomes[spots[0].move_name] += 1
    assert outcomes["Run-in"] > outcomes["Ejected"] + outcomes["Disqualification"] > 0
    assert outcomes["Ejected"] > 0 and outcomes["Disqualification"] > 0


def test_a_caught_run_in_disqualifies_the_side_it_helped():
    for seed in range(200):
        result = _run(seed, True)
        if result.finish_type == "disqualification":
            assert result.winner_id == "b"
            return
    pytest.fail("no disqualification in 200 runs")


def test_booked_interference_raises_the_helped_sides_win_odds():
    without = sum(_run(seed, False).winner_id == "a" for seed in range(200))
    with_run_in = sum(_run(seed, True).winner_id == "a" for seed in range(200))
    assert with_run_in > without


def test_outcome_is_recorded(db):
    m = _seed(db)
    isvc.attach(db, m, "f", "pal", "a")
    for seed in range(50):
        result = _run(seed, True)
        if any(s.move_name == "Ejected" for s in result.spots):
            assert isvc.record(m, result.spots) == "ejected"
            assert isvc.context(db, m) is None   # settled: never runs twice
            return
    pytest.fail("no ejection in 50 runs")


def test_the_booking_route_takes_a_run_in(booking_client):  # noqa: F811
    b = booking_client
    with b.sessions.begin() as s:
        s.add(ContractDB(world_id=b.world_id, federation_id=b.federation_id, wrestler_id=b.bench_id,
                         start_date="2026-01-01"))
    r = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": b.wrestler_ids, "match_type": "singles",
        "interference": {"helper_id": b.bench_id, "helps_id": b.wrestler_ids[0]}})
    assert r.status_code == 201, r.text
    with b.sessions() as s:
        match = s.get(MatchDB, r.json()["match_id"])
        assert match.notes["interference"] == {"helper_id": b.bench_id, "helps_id": b.wrestler_ids[0]}
    bad = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": b.roster_ids[3:5], "match_type": "singles",
        "interference": {"helper_id": b.bench_id, "helps_id": b.wrestler_ids[0]}})
    assert bad.status_code == 400 and "help someone in the match" in bad.json()["message"]
