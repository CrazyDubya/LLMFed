"""Unit tests for shared game_service date, formatting, and RNG roll utilities."""

from __future__ import annotations

import random
from types import SimpleNamespace

import pytest

from game_service import rng, title_prestige
from game_service.dates import (
    abs_days_between,
    days_after,
    days_between,
    days_between_prefix,
    safe_days_between,
)
from game_service.formatting import format_usd


# -- dates.py -----------------------------------------------------------------

def test_days_after_positive_negative_and_leap_day():
    assert days_after("2026-03-01", 7) == "2026-03-08"
    assert days_after("2026-03-01", 0) == "2026-03-01"
    assert days_after("2026-03-01", -1) == "2026-02-28"
    assert days_after("2024-02-28", 1) == "2024-02-29"
    with pytest.raises(ValueError):
        days_after("not-a-date", 5)


def test_days_between_strict():
    assert days_between("2026-03-01", "2026-03-15") == 14
    assert days_between("2026-03-15", "2026-03-01") == -14
    assert days_between("2026-03-01", "2026-03-01") == 0
    with pytest.raises(ValueError):
        days_between("2026-03-01T12:00:00", "2026-03-02")
    with pytest.raises(TypeError):
        days_between(None, "2026-03-02")  # type: ignore[arg-type]


def test_days_between_prefix_and_title_prestige_contract():
    assert days_between_prefix("2026-03-01T08:30:00", "2026-03-11T23:59:59") == 10
    assert title_prestige.days_between("2026-03-01T08:30:00", "2026-03-11T23:59:59") == 10
    assert title_prestige.days_between("2026-03-11", "2026-03-01") == -10
    with pytest.raises(ValueError):
        title_prestige.days_between("bad", "2026-03-01")


def test_safe_days_between_handles_missing_and_invalid():
    assert safe_days_between("2026-03-01", "2026-03-10") == 9
    assert safe_days_between("2026-03-10", "2026-03-01") == -9
    assert safe_days_between(None, "2026-03-10") is None
    assert safe_days_between("2026-03-01", None) is None
    assert safe_days_between("", "2026-03-10") is None
    assert safe_days_between("2026-03-01", "bad-date") is None
    assert safe_days_between(123, "2026-03-10") is None  # type: ignore[arg-type]


def test_abs_days_between_handles_direction_and_default():
    assert abs_days_between("2026-03-01", "2026-03-10") == 9
    assert abs_days_between("2026-03-10", "2026-03-01") == 9
    assert abs_days_between(None, "2026-03-10") == 0
    assert abs_days_between("invalid", "2026-03-10") == 0
    assert abs_days_between("invalid", "2026-03-10", default=-1) == -1


# -- formatting.py ------------------------------------------------------------

def test_format_usd_basic_suffix_and_none():
    assert format_usd(0) == "$0"
    assert format_usd(1500) == "$1,500"
    assert format_usd(1234567.6) == "$1,234,568"
    assert format_usd(-250) == "$-250"
    assert format_usd(1250, suffix="/week") == "$1,250/week"
    assert format_usd(None, none_text="an unknown sum") == "an unknown sum"
    assert format_usd(750, none_text="an unknown sum") == "$750"
    with pytest.raises(TypeError):
        format_usd(None)


# -- rng.py -------------------------------------------------------------------

def test_roll_seeded_is_repeatable_and_restores_global_random():
    world = SimpleNamespace(id="w1", world_config={"seed": 42})
    random.seed(99)
    expected = random.random()

    random.seed(99)
    a = rng.roll(world, "career-pitch:k1:2026-03-01")
    b = rng.roll(world, "career-pitch:k1:2026-03-01")
    assert a == b
    assert 0.0 <= a < 1.0
    assert random.random() == expected


def test_roll_unseeded_uses_global_random():
    world = SimpleNamespace(id="w1", world_config={})
    random.seed(123)
    expected = random.random()

    random.seed(123)
    assert rng.roll(world, "any-label") == expected


def test_isolated_roll_seeded_leaves_global_random_alone():
    world = SimpleNamespace(id="w1", world_config={"seed": 77})
    random.seed(5)
    expected = random.random()

    random.seed(5)
    first = rng.isolated_roll(world, "play:2026-03-01:Show:Ace:opening")
    second = rng.isolated_roll(world, "play:2026-03-01:Show:Ace:opening")
    assert first == second
    assert random.random() == expected


def test_isolated_roll_seed_zero_is_treated_as_seeded():
    world = SimpleNamespace(id="w1", world_config={"seed": 0})
    expected = random.Random(rng.derive(0, "play:beat")).random()
    assert rng.isolated_roll(world, "play:beat") == expected
    assert rng.isolated_roll(world, "play:beat", unseeded_fallback="derive") == expected


def test_isolated_roll_unseeded_global_vs_derive():
    w1 = SimpleNamespace(id="w1", world_config={})
    w2 = SimpleNamespace(id="w2", world_config={})

    # global fallback draws from Python's global random stream
    random.seed(321)
    expected = random.random()
    random.seed(321)
    assert rng.isolated_roll(w1, "play:beat", unseeded_fallback="global") == expected

    # derive fallback leaves global random untouched and distinguishes worlds
    random.seed(321)
    d1 = rng.isolated_roll(w1, "surprise:x", unseeded_fallback="derive")
    d1_again = rng.isolated_roll(w1, "surprise:x", unseeded_fallback="derive")
    d2 = rng.isolated_roll(w2, "surprise:x", unseeded_fallback="derive")
    d_none = rng.isolated_roll(None, "surprise:x", unseeded_fallback="derive")
    assert d1 == d1_again
    assert d1 != d2
    assert d_none == random.Random(rng.derive(0, "surprise:x:")).random()
    assert random.random() == expected

    with pytest.raises(ValueError):
        rng.isolated_roll(w1, "label", unseeded_fallback="invalid")
