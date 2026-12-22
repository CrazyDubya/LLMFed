"""Length sweet spot: a suggested match length, always 5 to 60 minutes."""

import pytest

from core_engine.match_rating import SWEET_SPOT_MAX, SWEET_SPOT_MIN, sweet_spot_minutes


def _s(stamina=50, technical=50, psychology=50, brawling=40, aerial=40, speed=40):
    return {"stamina": stamina, "technical": technical, "psychology": psychology, "brawling": brawling,
            "aerial": aerial, "speed": speed}


def test_fit_craftsmen_go_long_and_tired_brawlers_go_short():
    long = sweet_spot_minutes([_s(stamina=90, technical=85, psychology=85)] * 2)
    short = sweet_spot_minutes([_s(stamina=30, technical=30, brawling=90)] * 2, conditions=[40, 90])
    assert long["minutes"] > short["minutes"]
    assert "brawlers are best kept short and sharp" in short["reasons"] and "someone is worn down" in short["reasons"]
    assert "good enough workers to fill the time" in long["reasons"]


def test_main_event_adds_five():
    pair = [_s(), _s()]
    assert sweet_spot_minutes(pair, main_event=True)["minutes"] == sweet_spot_minutes(pair)["minutes"] + 5


@pytest.mark.parametrize("value", [0, 100])
def test_bounds_5_to_60(value):
    out = sweet_spot_minutes([_s(stamina=value, technical=value, psychology=value, brawling=100 - value)] * 2,
                             main_event=bool(value), conditions=[value, value])
    assert SWEET_SPOT_MIN <= out["minutes"] <= SWEET_SPOT_MAX
    assert sweet_spot_minutes([{"stamina": 1000, "technical": 1000, "psychology": 1000}] * 2,
                              main_event=True)["minutes"] == 60
    assert sweet_spot_minutes([{"stamina": -500}] * 2)["minutes"] == 5


def test_missing_stats_default_to_average():
    assert sweet_spot_minutes([None, None])["minutes"] == 18
    assert sweet_spot_minutes([])["minutes"] == 12
