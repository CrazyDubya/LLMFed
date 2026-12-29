"""More live calls: stretch a match, send the doctor, swap the order and cut to a promo."""

from types import SimpleNamespace

import pytest

from core_engine import match_db_integration
from game_service import live_show_service as live, show_simulation_service as sim
from models.game_models import GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, PromoDB
from tests.test_live_show import _book, _quiet, _world, db  # noqa: F401  (pytest fixture)


def _live(db, **kw):  # noqa: F811
    world, fed, other, roster = _world(db)
    show = _book(db, world, fed, roster, **kw)
    live.start(db, world, show)
    return world, show, roster


def _order(db, show):  # noqa: F811
    return [s.id for s in live.sim.card_segments(db, show)]


@pytest.mark.parametrize("before,after", [(3.0, 3.25), (4.9, 5.0), (2.9, 2.65)])
def test_more_time_makes_a_good_match_better_and_a_poor_one_worse(before, after):
    match, tired = MatchDB(), GameWrestlerDB(condition=50)
    result = SimpleNamespace(match_rating=before, duration_ticks=10)
    sim._stretch(match, result, [tired])
    assert match.match_rating == result.match_rating == after and match.duration_minutes == 14
    assert tired.condition == 50 - sim.GO_LONG_CONDITION


def test_nobody_is_injured_with_the_doctor_at_ringside(db, monkeypatch):  # noqa: F811
    world, show, roster = _live(db, matches=1, promo=False)
    live.call_audible(db, world, show, "send_doctor")
    monkeypatch.setattr(match_db_integration, "INJURY_HEALTH_THRESHOLD", 1000)
    monkeypatch.setattr(match_db_integration, "INJURY_PRONE_DIVISOR", 0.001)  # anyone would be hurt
    live.step(db, world, show, live.narrative_logger(db, world))
    db.flush()
    assert not any(w.is_injured for w in roster[:2])
    lines = [r.description for r in db.query(GameNarrativeLogDB).filter_by(event_type="doctor_stepped_in")]
    assert len(lines) == 2 and roster[0].name in " ".join(lines)


def test_without_the_doctor_they_are_hurt(db, monkeypatch):  # noqa: F811
    world, show, roster = _live(db, matches=1, promo=False)
    monkeypatch.setattr(match_db_integration, "INJURY_HEALTH_THRESHOLD", 1000)
    monkeypatch.setattr(match_db_integration, "INJURY_PRONE_DIVISOR", 0.001)
    live.step(db, world, show, _quiet)
    assert all(w.is_injured for w in roster[:2])


def test_swapping_moves_the_second_match_up_but_not_the_main_event(db):  # noqa: F811
    world, show, _ = _live(db, matches=3, promo=False)
    a, b, c = _order(db, show)
    view = live.call_audible(db, world, show, "swap_next")
    assert _order(db, show) == [b, a, c]
    assert view["segments"][0]["audible"].startswith("Moved up: ") and view["audibles_left"] == 2
    assert view["next_called"] is False and view["can_swap"] is True
    live.call_audible(db, world, show, "go_long")  # the match moved up can still be called
    live.step(db, world, show, _quiet)
    assert live.view(db, show)["can_swap"] is False
    with pytest.raises(live.LiveShowError, match="main event stays"):
        live.call_audible(db, world, show, "swap_next")
    for _ in range(2):
        live.step(db, world, show, _quiet)
    assert show.is_completed


def test_cutting_to_a_promo_puts_it_next(db):  # noqa: F811
    world, show, roster = _live(db, matches=2, promo=False)
    first = _order(db, show)
    live.step(db, world, show, _quiet)
    view = live.call_audible(db, world, show, "cut_to_promo", wrestler_id=roster[5].id)
    order = _order(db, show)
    assert [order[0], order[2]] == first and view["segments"][1]["status"] == "next"
    assert view["segments"][1]["title"] == f"Promo: {roster[5].name}"
    live.step(db, world, show, _quiet)
    promo = db.query(PromoDB).filter_by(wrestler_id=roster[5].id).one()
    assert promo is not None and live.view(db, show)["segments"][1]["rating"] is not None
    live.step(db, world, show, _quiet)
    assert show.is_completed


def test_the_speaker_comes_from_your_own_roster(db):  # noqa: F811
    world, show, roster = _live(db, matches=1, promo=False)
    from game_service import intent_service
    other = db.query(GameFederationDB).filter(GameFederationDB.id != show.federation_id).first()
    outsider = intent_service.roster(db, world.id, other.id)[0]
    for who in (None, "nobody", outsider.id):
        with pytest.raises(live.LiveShowError, match="your own roster"):
            live.call_audible(db, world, show, "cut_to_promo", wrestler_id=who)
    with pytest.raises(live.LiveShowError, match="only the last"):
        live.call_audible(db, world, show, "swap_next")


def test_card_changes_count_toward_the_three(db):  # noqa: F811
    world, show, _ = _live(db, matches=3, promo=False)
    live.call_audible(db, world, show, "swap_next")
    live.call_audible(db, world, show, "swap_next")
    live.call_audible(db, world, show, "cut_short")
    with pytest.raises(live.LiveShowError, match="used all"):
        live.call_audible(db, world, show, "swap_next")
