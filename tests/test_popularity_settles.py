"""Popularity drifts a little each week toward what someone has earned lately."""

import pytest

from game_service import popularity_service as pop
from models.game_models import GameWrestlerDB

DAY = "2026-03-02"


def _popularity(small):
    return {w.id: w.popularity for w in small.db.query(GameWrestlerDB)}


def test_the_target_reads_form_talking_and_belts():
    assert pop.earned(50, 0, 0, 3.0, False) == 38
    assert pop.earned(90, 0, 0, 3.0, False) == 48
    assert pop.earned(50, 6, 6, 4.0, True) == 38 + 15 + 6 + 5 + 12
    assert pop.earned(50, 0, 6, 2.0, False) == 38 - 15 - 6 + 5
    assert pop.earned(50, 1, 1, 3.0, False) == pytest.approx(38 + 20 / 3)  # one match proves less
    assert pop.earned(0, 0, 9, 0.0, False) == 5


def test_stars_and_losers_both_come_back_toward_their_form(small):
    small.fed("home")
    for wid, popularity in (("star", 100), ("loser", 0), ("gone", 90), ("hurt", 90), ("new", 90)):
        small.wrestler(wid, fed="home", popularity=popularity, last_booked_date="2026-02-20", stats={"charisma": 50},
                       is_injured=wid == "hurt")
    small.db.get(GameWrestlerDB, "new").last_booked_date = None
    small.show("s", "home", day="2026-02-20", is_completed=True)
    small.match("m", ["star"], ["loser"], show="s")
    small.show("old", "home", day="2025-12-01", is_completed=True)
    small.match("m0", ["gone"], ["loser"], show="old")

    pop.weekly_settle(small.db, small.world, DAY)

    # one match in the window: star earns 38 + (15 + 5) / 3, the loser 38 + (-15 + 5) / 3
    assert _popularity(small) == {"star": 95, "loser": 3, "gone": 85, "hurt": 90, "new": 90}


def test_nobody_is_pushed_past_their_level():
    assert pop.step(45, 44.0) == 0
    assert pop.step(40, 60.0) == 2
    assert pop.step(60, 40.0) == -2
