"""Run-ins booked in tag, handicap, triple threat and four-way matches."""

import random
from collections import Counter

import pytest

from core_engine.match_engine import ManagerContext, MatchSimulator
from game_service import interference_service as isvc, show_service
from models.game_models import MatchDB
from tests.test_match_engine import _make_participant

SIDES = {"tag_team": (0, 0, 1, 1), "handicap": (0, 1, 1), "triple_threat": (None,) * 3, "fatal_four_way": (None,) * 4}


def _run(match_type, seed, helps="a", booked=True, runs=1):
    random.seed(seed)
    people = [_make_participant(w.upper(), w, team=t) for w, t in zip("abcd", SIDES[match_type])]
    boss = ManagerContext(manager_id="pal", manager_name="Pal", client_wrestler_id=helps, booked=booked,
                          interference_skill=100, cunning=100)
    return MatchSimulator(match_type=match_type, card_position="main_event", managers=[boss]).simulate(people)


@pytest.mark.parametrize("match_type", ["tag_team", "handicap"])
def test_it_helps_the_whole_side_and_a_catch_can_cost_them(match_type):
    seen, side = Counter(), {"tag_team": {"a", "b"}, "handicap": {"b", "c"}}[match_type]
    for seed in range(120):
        result = _run(match_type, seed, helps="b")
        spots = [s for s in result.spots if s.move_type == "interference"]
        assert len(spots) <= 1
        for s in spots:
            seen[s.move_name] += 1
            helped = s.defender_id if s.move_name == "Disqualification" else s.attacker_id
            assert helped in side
            if s.is_finish:
                assert result.finish_type == "disqualification" and result.winner_id not in side
    assert sum(seen.values()) > 110 and min(seen["Run-in"], seen["Ejected"], seen["Disqualification"]) > 0


@pytest.mark.parametrize("match_type", ["triple_threat", "fatal_four_way"])
def test_nobody_is_disqualified_with_more_than_two_sides(match_type):
    seen = Counter(s.move_name for seed in range(120) for s in _run(match_type, seed).spots
                   if s.move_type == "interference")
    assert seen["Disqualification"] == 0 and seen["Run-in"] > seen["Ejected"] > 0
    wins = [sum(_run(match_type, seed, helps=who).winner_id == "a" for seed in range(120)) for who in ("a", "b")]
    assert wins[0] > wins[1]


@pytest.mark.parametrize("match_type", ["tag_team", "triple_threat"])
def test_managers_still_keep_to_the_matches_they_worked_before(match_type):
    assert not any(s.move_type == "interference" for seed in range(30)
                   for s in _run(match_type, seed, booked=False).spots)


def test_which_matches_take_one(small):
    small.fed("mine")
    small.show("raw", "mine")
    for wid in ("a", "b", "c", "d", "e", "f", "pal"):
        small.wrestler(wid, "mine")
    for match_type, ids in (("tag_team", "abcd"), ("handicap", "abc"), ("triple_threat", "abc"),
                            ("fatal_four_way", "abcd")):
        match = small.db.get(MatchDB, show_service.book_match(small.db, "raw", "w", list(ids), match_type).match_id)
        assert isvc.attach(small.db, match, "mine", "pal", "b")["helps_id"] == "b"
        assert isvc.context(small.db, match).booked
    chamber = show_service.book_match(small.db, "raw", "w", list("abcdef"), "elimination_chamber")
    with pytest.raises(isvc.InterferenceError, match="triple threat or fatal four way"):
        isvc.attach(small.db, small.db.get(MatchDB, chamber.match_id), "mine", "pal", "b")
