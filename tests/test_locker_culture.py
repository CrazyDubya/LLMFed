"""Locker room culture: strict, family and cutthroat change incident odds, weekly morale and show quality."""

import pytest

from game_service import culture_service as culture, incident_service as incidents
from game_service.ticker_query_helpers import get_federation_roster
from models.game_models import GameFederationDB, GameWrestlerDB, ShowDB
from tests.test_incidents import TODAY, _roster, _w
from tests.test_incidents import db  # noqa: F401  (pytest fixture)


def _fed(db, fid="home"):  # noqa: F811
    return db.get(GameFederationDB, fid)


def test_every_promotion_starts_balanced(db):  # noqa: F811
    fed = _fed(db)
    assert culture.culture_of(fed) == "balanced"
    assert culture.incident_multiplier(fed) == 1.0 and culture.show_lift(db, fed.id) == 0.0
    assert culture.weekly(db, fed) == 0


def test_unknown_culture_is_refused(db):  # noqa: F811
    with pytest.raises(culture.CultureError):
        culture.set_culture(_fed(db), "anarchy")
    assert culture.culture_of(_fed(db)) == "balanced"


@pytest.mark.parametrize("pick,mult,lift", [("strict", 0.6, 0.1), ("family", 0.8, -0.1), ("cutthroat", 1.6, 0.2)])
def test_each_culture_has_its_trade(db, pick, mult, lift):  # noqa: F811
    culture.set_culture(_fed(db), pick)
    assert culture.incident_multiplier(_fed(db)) == mult
    assert culture.show_lift(db, "home") == lift


def _roll_days(db, days, monkeypatch=None):  # noqa: F811
    hits = 0
    for d in range(days):
        date = f"2026-{4 + d // 28:02d}-{d % 28 + 1:02d}"
        row = incidents.roll(db, _w(db), _fed(db), date)
        if row is not None:
            hits += 1
            db.delete(row)
            db.flush()
    return hits


def _home_roster(db):  # noqa: F811
    return get_federation_roster(
        db, "home", active_only=True, exclude_loans=True,
        npc_only=True, exclude_injured=True, distinct=True, order_by=(GameWrestlerDB.id,),
    )


def test_cutthroat_rooms_have_more_trouble_on_the_same_days(db):  # noqa: F811
    _roster(db, "home", 6, morale=75)
    _w(db).world_config = {"seed": 7}
    for w in _home_roster(db):
        w.morale = 75
    db.flush()
    baseline = {}
    for pick in ("strict", "balanced", "cutthroat"):
        culture.set_culture(_fed(db), pick)
        for w in _home_roster(db):
            w.morale = 75
        db.flush()
        baseline[pick] = _roll_days(db, 112)
    assert baseline["strict"] <= baseline["balanced"] <= baseline["cutthroat"]
    assert baseline["strict"] < baseline["cutthroat"]


def test_weekly_morale_drift_respects_limits(db):  # noqa: F811
    _roster(db, "home", 3, morale=60)
    rows = _home_roster(db)
    rows[0].morale, rows[1].morale, rows[2].morale = 84, 50, 30
    db.flush()
    culture.set_culture(_fed(db), "family")
    assert culture.weekly(db, _fed(db)) == 3
    assert [w.morale for w in rows] == [85, 52, 32]
    culture.set_culture(_fed(db), "strict")
    assert culture.weekly(db, _fed(db)) == 2          # 32 is below strict's floor of 50: untouched
    assert [w.morale for w in rows] == [84, 51, 32]
    rows[1].morale = 36
    culture.set_culture(_fed(db), "cutthroat")
    culture.weekly(db, _fed(db))
    assert [w.morale for w in rows] == [82, 35, 32]   # stops at the floor of 35


def test_other_promotions_are_untouched(db):  # noqa: F811
    _roster(db, "away", 2, morale=60)
    culture.set_culture(_fed(db), "cutthroat")
    culture.weekly(db, _fed(db))
    assert all(w.morale == 60 for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.like("away%")))


def test_forecast_and_show_use_the_lift(db):  # noqa: F811
    from game_service import forecast_service
    culture.set_culture(_fed(db), "cutthroat")
    show = ShowDB(id="s", world_id="w", federation_id="home", name="Weekly", show_type="weekly",
                  game_date=TODAY, capacity=1000)
    db.add(show)
    db.flush()
    assert forecast_service.forecast(db, show)["show_rating"] is None   # no matches: nothing to lift
    assert culture.show_lift(db, "home") == 0.2
