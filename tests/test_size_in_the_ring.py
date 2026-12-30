"""Height and weight in a match: who can lift whom, and what the crowd makes of it."""

import random

import pytest

from core_engine import match_story, size
from core_engine.match_engine import MatchSimulator
from tests.test_match_engine import _make_participant


def _pair(small_kg=80, big_kg=130, power=50):
    return (_make_participant("Spark", "small", stats={"power": power}, weight_kg=small_kg),
            _make_participant("Mountain", "big", weight_kg=big_kg))


def test_the_chance_a_lift_fails():
    small, big = _pair()
    assert size.fail_chance(small, big) == pytest.approx(0.50)
    assert size.fail_chance(big, small) == 0.0
    strong, _ = _pair(power=100)
    assert size.fail_chance(strong, big) == pytest.approx(0.10)
    near, _ = _pair(small_kg=110)
    assert size.fail_chance(near, big) == 0.0
    tiny, giant = _pair(small_kg=70, big_kg=200)
    assert size.fail_chance(tiny, giant) == size.FAIL_MAX


def test_it_means_more_after_failing_once(monkeypatch):
    small, big = _pair()
    told = size.SizeStory()
    rolls = iter([0.9, 0.0, 0.9])
    monkeypatch.setattr(size.random, "random", lambda: next(rolls))
    assert told.lift(small, big, "Powerbomb") is None  # up first time: strong, but no story
    assert told.lift(small, big, "Powerbomb") == "failed"
    assert told.lift(small, big, "Dropkick") is None  # nobody lifts anybody with a dropkick
    assert told.lift(small, big, "Suplex") == "big" and told.big_lifts == 1


def test_evenly_matched_wrestlers_use_no_extra_luck(monkeypatch):
    a, b = _pair(100, 110)
    monkeypatch.setattr(size.random, "random", lambda: pytest.fail("rolled for no reason"))
    assert size.SizeStory().lift(a, b, "Powerbomb") is None


def test_reach():
    a, b = _pair()
    a.height_cm, b.height_cm = 200, 175
    assert size.reach(a, b, "Big Boot") == size.REACH_DAMAGE
    assert size.reach(a, b, "Suplex") == size.reach(b, a, "Big Boot") == 1.0


def test_matches_tell_it():
    seen = set()
    for seed in range(60):
        random.seed(seed)
        sim = MatchSimulator(planned_winner_id="small")
        result = sim.simulate(list(_pair()))
        failed = [s for s in result.spots if s.move_name == "Body Press"]
        assert all(s.attacker_id == "big" and s.was_reversed for s in failed)
        if sim.size.big_lifts:
            assert failed and match_story.SIZE_BEAT in result.story["beats"]
            assert any("GETS Mountain UP" in s.description for s in result.spots)
            seen.add("big")
        else:
            assert match_story.SIZE_BEAT not in (result.story or {}).get("beats", [])
            seen.add("none")
    assert seen == {"big", "none"}


def test_the_big_lift_lifts_the_rating():
    cast = match_story.Sides("a", "b")
    kw = dict(winner_id="a", finish_type="pinfall", interference=False, stakes=None)
    plain, big = (match_story.read([], cast, big_lift=b, **kw).rating_change for b in (False, True))
    assert big - plain == pytest.approx(match_story.BEAT_BONUS)
