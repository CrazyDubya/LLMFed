"""Working a gimmick match makes you better at it, however the match was booked."""

import pytest

from core_engine.match_aftermath import process_match_aftermath
from game_service.wrestler_lifecycle_service import calculate_stipulation_bonus, specialist_skill
from models.game_models import WrestlerStatsDB


@pytest.mark.parametrize("label,skill", [
    ("Steel Cage", "cage_specialist"), ("Steel Cage Match", "cage_specialist"), ("cage", "cage_specialist"),
    ("Hell in a Cell", "cage_specialist"), ("Ladder", "ladder_specialist"), ("No DQ", "hardcore_specialist"),
    ("I Quit", "hardcore_specialist"), ("Title Match", None), ("singles", None), ("", None), (None, None),
])
def test_every_way_of_naming_a_match_finds_its_skill(label, skill):
    assert specialist_skill(label) == skill


@pytest.mark.parametrize("booking,skill", [
    ({"match_type": "cage"}, "cage_specialist"),
    ({"match_type": "singles", "stipulation": "Steel Cage"}, "cage_specialist"),
    ({"match_type": "ladder", "stipulation": "Briefcase"}, "ladder_specialist"),
    ({"match_type": "cage", "stipulation": "No DQ"}, "cage_specialist"),
])
def test_both_wrestlers_grow_once(small, booking, skill):
    small.fed("home")
    for wid in "ab":
        small.wrestler(wid, fed="home", stats={skill: 20})
    process_match_aftermath(small.db, small.match("m", ["a"], ["b"], **booking), "2026-03-02")
    assert [getattr(s, skill) for s in small.db.query(WrestlerStatsDB)] == [22, 22]


def test_the_bonus_reads_the_same_names():
    assert calculate_stipulation_bonus(WrestlerStatsDB(cage_specialist=100), "Steel Cage") == 1.5
