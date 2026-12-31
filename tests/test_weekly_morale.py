"""Morale moves once a week, and a quiet week heals."""

import pytest

from game_service import world_ticker
from game_service.world_ticker import WorldTicker, weekly_morale_change

MONDAY, TUESDAY = "2026-03-02", "2026-03-03"


@pytest.fixture
def ticker(small, monkeypatch):
    monkeypatch.setattr(world_ticker.random, "random", lambda: 0.99)
    small.fed("home")
    small.wrestler("loser", fed="home", morale=60, win_streak=-4, last_booked_date="2026-03-01")
    small.wrestler("forgotten", fed="home", morale=60, last_booked_date="2026-02-01")
    small.wrestler("free", morale=30, last_booked_date="2026-01-01", win_streak=-9)
    small.wrestler("hot", fed="home", morale=60, win_streak=5, last_booked_date="2026-03-01")
    return WorldTicker(small.db, "w")


def _morale(small):
    return {w.id: w.morale for w in small.db.query(world_ticker.GameWrestlerDB)}


def test_a_week_of_days_moves_morale_once(small, ticker):
    ticker._process_morale(TUESDAY)
    assert set(_morale(small).values()) == {60, 30}

    ticker._process_morale(MONDAY)
    assert _morale(small) == {"loser": 55, "forgotten": 57, "free": 32, "hot": 63}


@pytest.mark.parametrize("morale,streak,unbooked,underpaid,expected", [
    (60, 0, 0, False, 0),       # nothing to say
    (49, 0, 0, False, 1),       # heals to even, no further
    (20, 0, 0, False, 2),
    (20, -3, 0, False, -5),     # a losing run stops the healing
    (60, -3, 20, True, -10),
    (60, 3, 20, False, 0),
    (15, -3, 20, True, -5),     # stops at the floor
    (10, -3, 20, False, 0),
    (4, -3, 20, False, 0),      # something else put them lower: no change either way
])
def test_what_one_week_does(morale, streak, unbooked, underpaid, expected):
    assert weekly_morale_change(morale, streak, unbooked, underpaid) == expected


def test_a_bad_time_at_home_weighs_for_four_weeks_and_then_its_over(small, monkeypatch):
    """A divorce used to take five morale every week for the rest of a career."""
    from game_service import persona_service
    from game_service.wrestler_lifecycle_service import tick_persona
    from models.game_models import LifeEventDB, WrestlerBackstoryDB

    small.fed("f")
    who = small.wrestler("ace", "f", morale=80)
    monkeypatch.setattr(persona_service, "generate_life_event", lambda *a, **k: None)
    tick_persona(small.db, "w", "2026-03-06")  # gives them a backstory and a gimmick
    home = small.db.query(WrestlerBackstoryDB).filter_by(wrestler_id="ace").one()
    home.personal_life_stability = 60
    small.add(LifeEventDB(wrestler_id="ace", world_id="w", game_date="2026-03-13", event_type="divorce",
                          description="", severity=7, morale_impact=-20, performance_impact=-5, is_active=True))
    morale, stability = [], []
    for day in ("2026-03-13", "2026-03-20", "2026-03-27", "2026-04-03", "2026-04-10", "2026-04-17"):
        tick_persona(small.db, "w", day)
        morale.append(who.morale)
        stability.append(home.personal_life_stability)
    assert morale == [75, 70, 65, 60, 60, 60]
    assert stability == [53, 46, 39, 32, 33, 34]
    assert small.db.query(LifeEventDB).one().resolved_date == "2026-04-03"
