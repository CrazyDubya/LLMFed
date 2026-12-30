"""Gauntlet match: one wrestler against a sequence, fatigue carried between falls."""

import random

import pytest

from core_engine import match_rules
from core_engine.match_engine import MatchParticipantState, MatchSimulator
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


def _state(wid, power=60):
    stats = {k: power for k in ("power", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
                                "speed", "charisma", "psychology", "selling")}
    return MatchParticipantState(wrestler_id=wid, name=wid.title(), health=100, stats=stats,
                                 finisher_name=f"{wid.title()} Driver")


def _run(seed, ids=("runner", "one", "two", "three"), winner=None):
    state = random.getstate()
    random.seed(seed)
    try:
        people = [_state(i) for i in ids]
        sim = MatchSimulator(planned_winner_id=winner, match_type="gauntlet", card_position="main_event")
        return sim.simulate(people), people
    finally:
        random.setstate(state)


def test_opponents_come_in_the_order_booked_and_every_fall_is_logged():
    result, _ = _run(1, winner="runner")
    order = result.order
    assert order["kind"] == "gauntlet"
    assert [e["id"] for e in order["entries"]] == ["runner", "one", "two", "three"]
    assert [f["id"] for f in order["eliminations"]] == ["one", "two", "three"]
    assert [f["fall"] for f in order["eliminations"]] == [1, 2, 3]
    assert all(f["by_id"] == "runner" for f in order["eliminations"])
    assert result.winner_id == "runner" and result.elimination_order == ["one", "two", "three"]
    minutes = [e["minute"] for e in order["entries"]]
    assert minutes == sorted(minutes)


def test_a_planned_opponent_ends_it_on_their_fall():
    result, _ = _run(2, winner="two")
    assert result.winner_id == "two"
    assert [f["id"] for f in result.order["eliminations"]] == ["one", "runner"]
    assert result.order["eliminations"][-1]["by_id"] == "two"


def test_fatigue_carries_from_fall_to_fall():
    """Left to play out, the runner wins fewer later falls than first falls."""
    first = later = later_tries = 0
    for seed in range(200):
        result, _ = _run(seed, ids=("runner", "a", "b", "c", "d", "e"))
        falls = result.order["eliminations"]
        first += falls[0]["by_id"] == "runner"
        for f in falls[1:]:
            later_tries += 1
            later += f["by_id"] == "runner"
    assert later_tries and first / 200 > later / later_tries


def test_size_rules():
    assert match_rules.sizes("gauntlet") == (3, 4, 5, 6)
    with pytest.raises(ValueError, match="three to six"):
        match_rules.check_size("gauntlet", 2)
    assert match_rules.finish_for("gauntlet", "disqualification") == "pinfall"
    assert match_rules.team_numbers("gauntlet", 4) == [None] * 4


def test_booking_a_gauntlet(booking_client):  # noqa: F811
    b = booking_client
    ok = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": b.roster_ids[:3], "match_type": "gauntlet"})
    assert ok.status_code == 201, ok.text
    short = b.client.post(f"/game/shows/{b.show_id}/matches", json={
        "participant_ids": b.roster_ids[3:5], "match_type": "gauntlet"})
    assert short.status_code == 400 and "three to six" in short.json()["message"]
