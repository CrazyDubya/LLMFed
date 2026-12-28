"""Financial statements: weekly lines add up to the budget, and quarters add up the weeks."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import finance_service as fs
from models.game_models import Base, FinanceWeekDB, GameFederationDB, ShowDB, WorldDB
from tests.test_booking_routes import booking_client  # noqa: F401 — shared fixture


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _seed(db):
    db.add(WorldDB(id="w", name="W"))
    fed = GameFederationDB(id="f", world_id="w", name="F", budget=100000.0)
    db.add(fed)
    db.add(ShowDB(id="tv", world_id="w", federation_id="f", name="Monday", show_type="weekly",
                  game_date="2026-03-02", is_completed=True, gate_revenue=40000, venue_cost=8000,
                  audience_impact={"merch_revenue": 5000, "merch_paid_to_talent": 1500}))
    db.add(ShowDB(id="ppv", world_id="w", federation_id="f", name="Mania", show_type="ppv",
                  game_date="2026-03-07", is_completed=True, gate_revenue=90000, ppv_buys=1000, venue_cost=99999))
    db.add(ShowDB(id="old", world_id="w", federation_id="f", name="Old", show_type="weekly",
                  game_date="2026-02-28", is_completed=True, gate_revenue=77777))
    db.flush()
    return fed


def test_the_weeks_lines_add_up_to_what_it_did_to_the_budget(db):
    fed = _seed(db)
    shows_net = 40000 - 8000 + 5000 - 1500 + 90000 + 1000 * 49.99 - 2500   # a celebrity's fee this week
    week = fs.record_week(db, fed, "2026-03-08", tv=20000, shows_net=shows_net, sponsors=3000,
                          salaries=60000, operations=10000, production=4000)
    lines = week.lines
    assert lines["gates"] == 130000 and lines["ppv"] == 49990 and lines["merch"] == 5000
    assert lines["venue"] == -8000 and lines["merch_to_talent"] == -1500     # PPVs pay no venue hire
    assert lines["other_show_money"] == -2500
    income = 20000 + shows_net + 3000
    expenses = 60000 + 10000 + 4000
    assert week.net == round(income - expenses, 2)
    assert week.net == round(sum(lines.values()), 2)


def test_quarters_add_up_their_weeks_and_keep_the_order(db):
    fed = _seed(db)
    for day, salaries in (("2026-03-15", 50000), ("2026-03-29", 50000), ("2026-04-05", 70000)):
        w = fs.record_week(db, fed, day, tv=20000, shows_net=0, sponsors=0, salaries=salaries, operations=0,
                           production=0)
        w.budget_after = 1.0
    db.flush()
    view = fs.statements(db, fed)
    assert [q["quarter"] for q in view["quarters"]] == ["2026 Q1", "2026 Q2"]
    q1 = view["quarters"][0]
    assert q1["weeks"] == 2 and q1["net"] == -60000
    assert {c["key"]: c["amount"] for c in q1["costs"]}["salaries"] == -100000
    assert q1["total_income"] + q1["total_costs"] + q1["other"]["amount"] == q1["net"]
    weeks = db.query(FinanceWeekDB).filter(FinanceWeekDB.week_ending < "2026-04-01").all()
    assert round(sum(w.net for w in weeks), 2) == q1["net"]
    assert len(fs.statements(db, fed, quarters=1)["quarters"]) == 1


def test_quarter_labels():
    assert fs.quarter_of("2026-01-01") == "2026 Q1" and fs.quarter_of("2026-12-31") == "2026 Q4"


def test_a_real_week_reconciles_with_the_budget(booking_client, monkeypatch):  # noqa: F811
    from game_service import show_simulation_service, viewership_service
    from game_service.world_ticker import WorldTicker

    b = booking_client
    monkeypatch.setattr(viewership_service.random, "uniform", lambda *_: 0)
    created = b.client.post(f"/game/federations/{b.federation_id}/shows", json={
        "name": "Tour", "game_date": "2026-01-12", "show_type": "weekly", "region": "Midwest"}).json()
    assert b.client.post(f"/game/shows/{created['id']}/promos",
                         params={"wrestler_id": b.wrestler_ids[0]}).status_code == 201
    with b.sessions.begin() as s:
        show_simulation_service.simulate_show(s, s.get(ShowDB, created["id"]), s.get(WorldDB, b.world_id),
                                              lambda *a, **k: None)
    with b.sessions.begin() as s:
        before = s.get(GameFederationDB, b.federation_id).budget
        ticker = WorldTicker(s, b.world_id)
        ticker.world.current_game_date = "2026-01-18"
        ticker._economy_tick()
        fed = s.get(GameFederationDB, b.federation_id)
        week = s.query(FinanceWeekDB).filter_by(federation_id=b.federation_id).one()
        assert week.net == pytest.approx(fed.budget - before, abs=0.02)
        assert week.budget_after == pytest.approx(fed.budget, abs=0.01)
        assert week.lines["gates"] == pytest.approx(s.get(ShowDB, created["id"]).gate_revenue, abs=0.01)
