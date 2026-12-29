"""Suspended for refusing to lose is a suspension, not an injury."""

import pytest

from core_engine.match_aftermath import process_match_aftermath
from game_service import injuries
from game_service.wrestler_lifecycle_service import recover_injury

DAY = "2026-03-02"


@pytest.fixture
def shoot(small):
    small.fed("home", kayfabe_strictness=90)
    a, b = (small.wrestler(wid, fed="home", condition=80) for wid in ("rebel", "victim"))

    def run():
        match = small.match("m", ["rebel"], ["victim"], simulation_log=[
            {"attacker": "rebel", "defender": "victim", "is_shoot": True}])
        process_match_aftermath(small.db, match, DAY)
        return a
    return a, run


def test_the_roster_says_suspended_and_they_come_back_fresh(shoot):
    _, run = shoot
    rebel = run()
    assert rebel.injury["plan"] == "suspended" and injuries.describe(rebel.injury) == "suspension"
    with pytest.raises(ValueError, match="is suspended, not hurt"):
        injuries._check_hurt(rebel, DAY)

    assert recover_injury(rebel, rebel.injury_return_date)
    assert rebel.condition == 100 and not rebel.is_injured


def test_someone_already_hurt_stays_hurt_and_out_for_the_longer_of_the_two(shoot):
    rebel, run = shoot
    injuries.injure(rebel, DAY, 30, cause="botch", part="knee")
    run()
    assert rebel.injury["body_part"] == "knee" and rebel.injury_return_date == "2026-09-28"
