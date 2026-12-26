"""Booms and slumps: a seeded, bounded world cycle that moves attendance and TV money."""

from types import SimpleNamespace

from game_service import business_cycle_service as cycle, viewership_service as vs
from models.game_models import GameFederationDB, WorldDB
from tests.test_forecast import _seed
from tests.test_forecast import db  # noqa: F401  (pytest fixture)


def _world(seed=42, on=True):
    return SimpleNamespace(id="w", world_config={"seed": seed, cycle.CONFIG_KEY: on})


def _days(n, start="2026-01-01"):
    from datetime import date, timedelta
    d0 = date.fromisoformat(start)
    return [(d0 + timedelta(days=i)).isoformat() for i in range(n)]


def test_off_means_no_change():
    assert cycle.multiplier(_world(on=False), "2026-06-01") == 1.0
    assert cycle.multiplier(SimpleNamespace(id="w", world_config={}), "2026-06-01") == 1.0
    assert cycle.describe(_world(on=False), "2026-06-01")["enabled"] is False


def test_bounded_and_reaches_both_ends():
    values = [cycle.multiplier(_world(), d) for d in _days(1000)]
    assert min(values) >= 1 - cycle.AMPLITUDE and max(values) <= 1 + cycle.AMPLITUDE
    assert max(values) > 1.10 and min(values) < 0.90


def test_same_seed_same_cycle_other_seed_differs():
    days = _days(60, "2027-03-01")
    a = [cycle.multiplier(_world(7), d) for d in days]
    assert a == [cycle.multiplier(_world(7), d) for d in days]
    assert a != [cycle.multiplier(_world(8), d) for d in days]


def test_slow_moving():
    days = _days(400)
    values = [cycle.multiplier(_world(), d) for d in days]
    assert max(abs(x - y) for x, y in zip(values, values[1:])) <= 0.0025


def test_describe_names_the_phase():
    world = _world()
    seen = {cycle.describe(world, d)["phase"] for d in _days(1000)}
    assert seen == {"boom", "slump", "steady"}
    row = cycle.describe(world, "2026-06-01")
    assert row["trend"] in ("rising", "falling") and row["percent"] == round((row["multiplier"] - 1) * 100)


def test_attendance_rides_the_cycle(db):  # noqa: F811
    show = _seed(db)
    world, fed = db.get(WorldDB, "w"), db.get(GameFederationDB, "f")
    fed.prestige = 40
    db.flush()
    plain = vs.attendance_for(db, show, fed, 20.0)[0]
    world.world_config = {"seed": 42, cycle.CONFIG_KEY: True}
    db.flush()
    m = cycle.multiplier(world, show.game_date)
    assert m != 1.0
    moved = vs.attendance_for(db, show, fed, 20.0)[0]
    assert (moved > plain) == (m > 1.0) and moved != plain


def test_new_worlds_have_it_on(db):  # noqa: F811
    from game_service.world_service import create_world
    world = create_world(db, "Cycle", "", host_user_id=None)
    assert world.world_config[cycle.CONFIG_KEY] is True
    off = create_world(db, "Flat", "", host_user_id=None, world_config={cycle.CONFIG_KEY: False})
    assert off.world_config[cycle.CONFIG_KEY] is False
