"""Medical staff: a weekly cost that brings injured wrestlers back sooner."""

import pytest

from game_service import business_office, finance_service, medical_service as medical
from models.federation_models import FederationBusinessDB
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB
from tests.test_incidents import db  # noqa: F401  (pytest fixture)

SUNDAY = "2026-04-05"


def _hurt(db, wid, back, plan="rest", fed="home"):  # noqa: F811
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), is_injured=True, injury_return_date=back,
                          injury={"plan": plan, "severity": "moderate"} if plan != "legacy" else None))
    db.flush()
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                      salary_weekly=1000, start_date="2026-01-01", end_date="2027-01-01"))
    db.flush()


def _office(db, level):  # noqa: F811
    fed = db.get(GameFederationDB, "home")
    office = business_office.get_or_create(db, fed)
    business_office.set_levers(db, fed, None, None, level)
    db.flush()
    return fed, office


def test_no_staff_changes_nothing(db):  # noqa: F811
    _hurt(db, "a", "2026-05-01")
    fed, office = _office(db, "none")
    assert medical.treat(db, fed, office, SUNDAY) == [] and medical.weekly_cost(office) == 0.0
    assert db.get(GameWrestlerDB, "a").injury_return_date == "2026-05-01"


@pytest.mark.parametrize("level,days", [("basic", 1), ("good", 2), ("elite", 3)])
def test_each_level_brings_returns_forward(db, level, days):  # noqa: F811
    _hurt(db, "a", "2026-05-01")
    fed, office = _office(db, level)
    medical.treat(db, fed, office, SUNDAY)
    assert db.get(GameWrestlerDB, "a").injury_return_date == f"2026-04-{30 - days + 1:02d}"


def test_only_real_injuries_on_the_roster_heal_faster(db):  # noqa: F811
    _hurt(db, "rest", "2026-05-01")
    _hurt(db, "old", "2026-05-01", plan="legacy")
    _hurt(db, "off", "2026-05-01", plan="written_off")
    _hurt(db, "susp", "2026-05-01", plan="suspended")
    _hurt(db, "time", "2026-05-01", plan="time_off")
    _hurt(db, "town", "2026-05-01", plan="left_town")
    _hurt(db, "away", "2026-05-01", fed="away")
    _hurt(db, "soon", "2026-04-07")
    fed, office = _office(db, "elite")
    moved = {m["wrestler_id"]: m["to"] for m in medical.treat(db, fed, office, SUNDAY)}
    assert moved == {"rest": "2026-04-28", "old": "2026-04-28", "off": "2026-04-28", "soon": "2026-04-06"}


def test_refuses_an_unknown_level(db):  # noqa: F811
    fed = db.get(GameFederationDB, "home")
    with pytest.raises(ValueError, match="Medical staff is"):
        business_office.set_levers(db, fed, None, None, "magic")


def test_settle_week_charges_and_records_the_line(db):  # noqa: F811
    _hurt(db, "a", "2026-05-01")
    fed, office = _office(db, "good")
    world = db.get(WorldDB, "w")
    world.current_game_date = SUNDAY
    out = business_office.settle_week(db, world, fed, salaries=1000.0, operations=5000.0, shows_net=0.0)
    assert out["medical"] == 6000.0 and out["expense"] == 6000.0
    assert db.query(FederationBusinessDB).filter_by(federation_id="home").one().last_week["costs"]["medical"] == 6000.0
    assert "back sooner" in " ".join(office.last_week["notes"])
    week = finance_service.record_week(db, fed, SUNDAY, tv=0, shows_net=0, sponsors=0, salaries=1000,
                                       operations=5000, production=0, medical=out["medical"])
    assert week.lines["medical"] == -6000.0
    db.flush()
    costs = finance_service.statements(db, fed)["quarters"][0]["costs"]
    assert {"key": "medical", "label": "Medical staff", "amount": -6000.0} in costs
