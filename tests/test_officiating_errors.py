"""Officiating errors: rare missed pins and fast counts mark a result controversial."""

from core_engine.match_engine import MatchResult, MatchSpot
from game_service import officiating_service as osvc


NAMES = {"a": "Ace", "b": "Blaze"}


def _result(i, finish="pinfall", winner="a"):
    spots = [MatchSpot(tick=t, attacker_id="a", defender_id="b", move_name="Slam", move_type="power", damage=5)
             for t in range(10 + i % 7)]
    return MatchResult(winner_id=winner, finish_type=finish, match_rating=round(2 + (i % 30) / 10, 2),
                       duration_ticks=12 + i % 13, spots=spots, crowd_heat=60)


def _rate(trait, n=3000):
    return sum(osvc.check(_result(i), {**NAMES, "c": str(i)}, "Earl", trait) is not None for i in range(n)) / n


def test_rate_is_rare_and_depends_on_the_referee():
    base, strict, lenient = _rate(None), _rate("strict"), _rate("lenient")
    assert 0.015 < base < 0.05
    assert strict < base < lenient


def test_the_same_match_always_gets_the_same_call():
    hits = [i for i in range(400) if osvc.check(_result(i), {**NAMES, "c": str(i)}, "Earl", None)]
    again = [i for i in range(400) if osvc.check(_result(i), {**NAMES, "c": str(i)}, "Earl", None)]
    assert hits and hits == again


def test_only_pinfalls_with_a_winner_can_go_wrong():
    for i in range(500):
        assert osvc.check(_result(i, finish="submission"), {**NAMES, "c": str(i)}, "Earl", "lenient") is None
        assert osvc.check(_result(i, winner=None), {**NAMES, "c": str(i)}, "Earl", "lenient") is None


class _Match:
    notes = None


def test_controversy_flag_and_text_are_saved_and_heat_drops():
    for i in range(1000):
        names = {**NAMES, "c": str(i)}
        result = _result(i)
        if osvc.check(result, names, "Earl Hebner", None):
            m = _Match()
            found = osvc.apply(m, result, names, "Earl Hebner", None)
            assert m.notes["controversy"] == found and found["kind"] in osvc.KINDS
            assert "Earl Hebner" in found["text"] and result.crowd_heat == 60 - osvc.HEAT_COST
            return
    raise AssertionError("no controversy in 1000 matches")
