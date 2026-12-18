"""House shows: off TV, cheaper, regional, and a place to try pairings."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import house_shows, show_service
from game_service import storyline_service as sl_svc
from game_service.inter_federation_service import grow_show_market
from game_service.show_simulation_service import simulate_show
from models.game_models import Base, GameFederationDB, MerchSalesDB, ShowDB
from tests.test_fan_voice import _quiet, _world


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest.fixture(autouse=True)
def llm_off(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)


async def _book(db, world, fed, roster, show_type, region="Midwest", name=None):
    show = await show_service.create_show(db, world.id, fed.id, name or show_type, show_type=show_type,
                                    game_date=world.current_game_date, region=region, capacity=2000)
    await show_service.book_match(db, show.id, world.id, [roster[0].id, roster[1].id])
    await show_service.book_match(db, show.id, world.id, [roster[2].id, roster[3].id])
    await db.flush()
    return show


def test_verdicts():
    assert house_shows.verdict(4.0) == "worth a TV slot"
    assert house_shows.verdict(3.0) == "solid"
    assert house_shows.verdict(2.0) == "needs work"
    assert house_shows.verdict(None) == "didn't happen"


def test_a_house_show_costs_less_than_a_taping():
    tv = show_service.show_market_fields("weekly", "Midwest", 2000)
    house = show_service.show_market_fields("house_show", "Midwest", 2000)
    assert house["venue_cost"] == pytest.approx(tv["venue_cost"] * house_shows.VENUE_COST_FACTOR)


def test_house_shows_grow_a_market_faster():
    a, b = GameFederationDB(regional_strength={"Midwest": 50}), GameFederationDB(regional_strength={"Midwest": 50})
    grow_show_market(a, "Midwest", 4.0, 0.9)
    grow_show_market(b, "Midwest", 4.0, 0.9, factor=house_shows.MARKET_GROWTH_FACTOR)
    assert b.regional_strength["Midwest"] - 50 == pytest.approx((a.regional_strength["Midwest"] - 50) * 1.5, abs=0.15)


async def test_house_tickets_are_cheaper_and_the_market_matters_more(db, monkeypatch):
    from game_service import viewership_service as vs
    world, fed, _title, roster = await _world(db)
    monkeypatch.setattr(vs.random, "uniform", lambda a, b: 0.0)
    fed.regional_strength = {"Midwest": 90}
    tv = ShowDB(world_id=world.id, federation_id=fed.id, name="TV", show_type="weekly", region="Midwest",
                capacity=100_000, game_date=world.current_game_date)
    house = ShowDB(world_id=world.id, federation_id=fed.id, name="House", show_type="house_show",
                   region="Midwest", capacity=100_000, game_date=world.current_game_date)
    tv_att, tv_price, _ = await vs.calculate_attendance(db, tv, fed, 50)
    house_att, house_price, _ = await vs.calculate_attendance(db, house, fed, 50)
    assert house_att > tv_att  # a hot market fills more seats off TV
    tv_fill, house_fill = tv_att / 100_000, house_att / 100_000
    demand = lambda fill: 0.8 + fill * 0.4  # noqa: E731
    assert house_price == pytest.approx(
        tv_price * house_shows.TICKET_FACTOR * demand(house_fill) / demand(tv_fill), rel=0.01)


async def test_a_played_house_show_stays_off_tv(db, monkeypatch):
    world, fed, _title, roster = await _world(db)
    roster[0].ring_rust_days = 40
    roster[1].ring_rust_days = 3
    prestige, fans = fed.prestige, dict(fed.fan_base_snapshot or {})
    strength = (fed.regional_strength or {}).get("Midwest", 50)
    calls = []
    monkeypatch.setattr(sl_svc, "check_match_storyline_triggers", lambda *a, **k: calls.append(a))
    show = await _book(db, world, fed, roster, "house_show")
    await simulate_show(db, show, world, _quiet)
    await db.flush()

    assert show.is_completed and show.tv_rating is None and show.quarter_hours is None
    assert fed.prestige == prestige and (fed.fan_base_snapshot or {}) == fans
    assert calls == []  # feuds don't end off TV
    report = show.audience_impact
    assert report["house_show"] and report["region"] == "Midwest"
    assert report["market_strength"]["before"] == strength
    assert report["market_strength"]["after"] >= strength
    assert len(report["pairings"]) == 2
    assert all(p["verdict"] in ("worth a TV slot", "solid", "needs work") for p in report["pairings"])
    assert roster[0].name in report["rust_shaken_off"] and roster[1].name not in report["rust_shaken_off"]
    assert roster[0].ring_rust_days == 0 and roster[0].last_booked_date == world.current_game_date
    assert report["merch_revenue"] == pytest.approx(show.attendance * house_shows.MERCH_PER_HEAD)
    rows = list((await db.scalars(select(MerchSalesDB).filter_by(federation_id=fed.id))).all())
    assert sum(r.revenue for r in rows) == pytest.approx(report["merch_revenue"], abs=0.1)


async def test_a_tv_show_still_settles_feuds_and_moves_the_fans(db, monkeypatch):
    world, fed, _title, roster = await _world(db)
    calls = []
    monkeypatch.setattr(sl_svc, "check_match_storyline_triggers", lambda *a, **k: calls.append(a))
    show = await _book(db, world, fed, roster, "weekly")
    await simulate_show(db, show, world, _quiet)
    assert len(calls) == 2
    assert not (show.audience_impact or {}).get("house_show")


async def test_the_card_shows_what_the_house_show_told_you_without_the_money(db):
    from api_gateway.routes.booking_routes import api_get_show_card
    from api_gateway.security import TokenData
    world, fed, _title, roster = await _world(db)
    show = await _book(db, world, fed, roster, "house_show")
    await simulate_show(db, show, world, _quiet)
    await db.flush()
    card = await api_get_show_card(show.id, TokenData(user_id="anyone", username="anyone"), db)
    report = card.house_report.model_dump()
    assert report["region"] == "Midwest" and len(report["pairings"]) == 2
    assert "merch_revenue" not in report and "market_strength" not in report

    tv = await _book(db, world, fed, roster, "weekly", name="TV")
    await simulate_show(db, tv, world, _quiet)
    assert (await api_get_show_card(tv.id, TokenData(user_id="anyone", username="anyone"), db)).house_report is None
