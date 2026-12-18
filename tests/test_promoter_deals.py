from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Deals between player promoters: loans and trades, the daily tick, and the routes."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import contract_renewal_service as renewals
from game_service import inter_federation_service as market
from game_service import promoter_deal_service as deals
from game_service.show_simulation_service import simulate_show
from models.db_models import Base
from models.game_models import (
    ChampionshipDB, ContractDB, ContractRenewalDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB,
    MatchDB, MatchParticipantDB, PlayerDB, PromoterDealDB, ShowDB, ShowSegmentDB, UserDB, WorldDB,
)

TODAY = "2026-04-01"


class Feed:
    def __init__(self):
        self.public, self.private = [], []

    def log(self, event_type, description, involved=None, importance=5):
        self.public.append((event_type, description))

    def private_event(self, text, **who):
        self.private.append((text, who))


async def _world(db):
    db.add(WorldDB(id="w", name="Deals", current_game_date=TODAY))
    for fid, npc in (("home", False), ("away", False), ("ai", True)):
        db.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                budget=100_000))
    await db.flush()
    for user, fid in (("u-home", "home"), ("u-away", "away")):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        await db.flush()
        db.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    await db.flush()


async def _wrestler(db, wid, fed, *, salary=3000, ends="2027-01-01"):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title()))
    await db.flush()
    contract = ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                          salary_weekly=salary, start_date="2026-01-01", end_date=ends)
    db.add(contract)
    await db.flush()
    return contract


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    await _world(session)
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _w(db):
    return await db.get(WorldDB, "w")


async def _active(db, wid):
    return list((await db.scalars(select(ContractDB).filter_by(wrestler_id=wid, status="active"))).all())


async def _day(db, date):
    world = await _w(db)
    world.current_game_date = date
    feed = Feed()
    await deals.process_deals(db, world, date, feed.log, feed.private_event)
    await db.flush()
    return feed


# ---------------------------------------------------------------------------
# Who can deal
# ---------------------------------------------------------------------------

async def test_only_player_promotions_can_deal(db):
    await _wrestler(db, "ace", "home")
    with pytest.raises(ValueError, match="another promotion run by a player"):
        await deals.propose_loan(db, await _w(db), "home", "ai", "ace", 4)
    with pytest.raises(ValueError, match="run by a player"):
        await deals.propose_loan(db, await _w(db), "ai", "home", "ace", 4)
    with pytest.raises(ValueError, match="another promotion"):
        await deals.propose_loan(db, await _w(db), "home", "home", "ace", 4)
    assert [f.id for f in await deals.partners(db, "w", "home")] == ["away"]


@pytest.mark.parametrize("weeks", [0, 9])
async def test_a_loan_runs_one_to_eight_weeks(db, weeks):
    await _wrestler(db, "ace", "home")
    with pytest.raises(ValueError, match="1 to 8 weeks"):
        await deals.propose_loan(db, await _w(db), "home", "away", "ace", weeks)


async def test_champions_cannot_be_loaned_or_traded(db):
    await _wrestler(db, "champ", "home")
    db.add(ChampionshipDB(id="belt", world_id="w", federation_id="home", name="Belt", current_holder_id="champ"))
    await db.flush()
    with pytest.raises(ValueError, match="holds a title"):
        await deals.propose_loan(db, await _w(db), "home", "away", "champ", 2)
    with pytest.raises(ValueError, match="holds a title"):
        await deals.propose_trade(db, await _w(db), "home", "away", ["champ"], [])
    assert await deals.dealable(db, await _w(db), "home") == []


async def test_wrestlers_in_talks_booked_or_played_are_held_back(db):
    for wid in ("talks", "booked", "played", "free"):
        await _wrestler(db, wid, "home")
    db.add(ContractRenewalDB(world_id="w", contract_id="c-talks", wrestler_id="talks", federation_id="home",
                             current_salary=3000, ask_salary=3000, deadline="2027-01-01", opened_date=TODAY))
    db.add(ShowDB(id="next", world_id="w", federation_id="home", name="Next", game_date="2026-04-05"))
    db.add(MatchDB(id="m", world_id="w"))
    await db.flush()
    db.add(ShowSegmentDB(show_id="next", position=1, segment_type="match", match_id="m"))
    db.add(MatchParticipantDB(match_id="m", wrestler_id="booked"))
    db.add(UserDB(id="u-pl", username="pl", email="pl@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-pl", world_id="w", player_type="wrestler", wrestler_id="played"))
    await db.flush()
    assert [r["wrestler_id"] for r in await deals.dealable(db, await _w(db), "home")] == ["free"]
    with pytest.raises(ValueError, match="contract talks"):
        await deals.propose_loan(db, await _w(db), "home", "away", "talks", 2)
    with pytest.raises(ValueError, match="booked"):
        await deals.propose_loan(db, await _w(db), "home", "away", "booked", 2)
    with pytest.raises(ValueError, match="played by someone"):
        await deals.propose_loan(db, await _w(db), "home", "away", "played", 2)


async def test_a_wrestler_can_only_be_in_one_open_deal(db):
    await _wrestler(db, "ace", "home")
    await deals.propose_loan(db, await _w(db), "home", "away", "ace", 2)
    with pytest.raises(ValueError, match="already in a deal"):
        await deals.propose_trade(db, await _w(db), "home", "away", ["ace"], [])


async def test_a_loan_cannot_outlast_the_contract(db):
    await _wrestler(db, "ace", "home", ends="2026-04-20")
    with pytest.raises(ValueError, match="before a 4-week loan"):
        await deals.propose_loan(db, await _w(db), "home", "away", "ace", 4)
    assert (await deals.propose_loan(db, await _w(db), "home", "away", "ace", 2)).terms["weeks"] == 2


# ---------------------------------------------------------------------------
# Loans
# ---------------------------------------------------------------------------

async def test_asking_to_borrow_makes_the_owner_the_lender(db):
    await _wrestler(db, "ace", "away", salary=4000)
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 3, fee=5000)
    assert deal.terms["lender_federation_id"] == "away"
    assert deal.terms["borrower_federation_id"] == "home"
    assert deal.terms["salary_weekly"] == 4000
    assert deal.respond_by == "2026-04-08"


async def test_an_accepted_loan_moves_the_wrestler_and_the_fee(db):
    await _wrestler(db, "ace", "home", salary=4000)
    deal = await deals.propose_loan(db, await _w(db), "away", "home", "ace", 3, fee=5000)  # away asks to borrow
    feed = Feed()
    await deals.accept(db, deal, await _w(db), feed.log)
    stand_in, = await _active(db, "ace")
    assert stand_in.federation_id == "away" and stand_in.salary_weekly == 4000
    assert stand_in.loan_deal_id == deal.id and stand_in.end_date == "2026-04-22"
    assert (await db.get(ContractDB, "c-ace")).status == "loaned"
    assert (await db.get(GameFederationDB, "away")).budget == 95_000
    assert (await db.get(GameFederationDB, "home")).budget == 105_000
    assert deal.status == "active" and deal.ends_on == "2026-04-22"
    assert feed.public == [("wrestler_loaned", "Ace joins AWAY on loan from HOME for 3 weeks.")]


async def test_the_borrower_must_afford_the_fee(db):
    await _wrestler(db, "ace", "home")
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 3, fee=500_000)
    with pytest.raises(ValueError, match="can't cover"):
        await deals.accept(db, deal, await _w(db), Feed().log)
    assert deal.status == "proposed"


async def test_a_loan_ends_and_the_wrestler_goes_home(db):
    await _wrestler(db, "ace", "home")
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 1)
    await deals.accept(db, deal, await _w(db), Feed().log)
    db.add(ChampionshipDB(id="away-belt", world_id="w", federation_id="away", name="Belt", current_holder_id="ace"))
    await db.flush()
    assert (await _day(db, "2026-04-07")).private == []
    feed = await _day(db, "2026-04-08")
    home, = await _active(db, "ace")
    assert home.id == "c-ace" and home.federation_id == "home"
    assert (await db.get(ContractDB, deal.terms["loan_contract_id"])).status == "loan_ended"
    assert (await db.get(ChampionshipDB, "away-belt")).current_holder_id is None
    assert deal.status == "completed"
    assert "back on HOME's roster" in feed.private[0][0]


async def test_a_wrestler_who_retires_on_loan_does_not_come_back(db):
    await _wrestler(db, "ace", "home")
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 1)
    await deals.accept(db, deal, await _w(db), Feed().log)
    stand_in = await db.get(ContractDB, deal.terms["loan_contract_id"])
    stand_in.status = "terminated"
    (await db.get(GameWrestlerDB, "ace")).is_active = False
    await _day(db, "2026-04-08")
    assert (await db.get(ContractDB, "c-ace")).status == "terminated"
    assert await _active(db, "ace") == []


async def test_unanswered_offers_lapse_after_a_week(db):
    await _wrestler(db, "ace", "home")
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 2)
    await _day(db, "2026-04-07")
    assert deal.status == "proposed"
    feed = await _day(db, "2026-04-08")
    assert deal.status == "expired"
    assert feed.private[0][1] == {"federation_ids": ["home"]}


async def test_decline_and_withdraw_only_while_proposed(db):
    await _wrestler(db, "ace", "home")
    await _wrestler(db, "bo", "home")
    first = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 2)
    second = await deals.propose_loan(db, await _w(db), "home", "away", "bo", 2)
    deals.decline(db, first, TODAY)
    deals.withdraw(db, second, TODAY)
    assert (first.status, second.status) == ("declined", "withdrawn")
    with pytest.raises(ValueError):
        await deals.accept(db, first, await _w(db), Feed().log)
    assert (await deals.propose_loan(db, await _w(db), "home", "away", "ace", 2)).status == "proposed"


async def test_loans_stay_out_of_renewals_and_the_talent_market(db):
    await _wrestler(db, "ace", "home", ends="2026-04-25")
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 2)
    await deals.accept(db, deal, await _w(db), Feed().log)
    stand_in = await db.get(ContractDB, deal.terms["loan_contract_id"])
    await renewals.process_renewals(db, await _w(db), TODAY, Feed().log, Feed().private_event)
    assert (await db.scalar(select(func.count()).select_from(ContractRenewalDB)) or 0) == 0
    with pytest.raises(ValueError, match="on loan"):
        await renewals.open_early(db, stand_in, await db.get(GameWrestlerDB, "ace"), TODAY)
    assert len((await db.execute(market._market_contracts_stmt(await _w(db), "ai"))).all()) == 0


async def test_the_ticker_does_not_call_a_loan_ending_a_free_agency(db):
    from game_service.world_ticker import WorldTicker
    await _wrestler(db, "ace", "home")
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "ace", 1)
    await deals.accept(db, deal, await _w(db), Feed().log)
    await db.commit()
    ticker = WorldTicker(db, "w")
    await ticker._check_contracts("2026-04-09")
    assert (await db.get(ContractDB, deal.terms["loan_contract_id"])).status == "active"


# ---------------------------------------------------------------------------
# Trades
# ---------------------------------------------------------------------------

async def test_a_trade_swaps_contracts_unchanged_with_cash(db):
    await _wrestler(db, "ace", "home", salary=5000)
    await _wrestler(db, "bo", "away", salary=2000, ends="2026-09-01")
    deal = await deals.propose_trade(db, await _w(db), "home", "away", ["ace"], ["bo"], cash=-10_000)
    assert deal.terms["salaries"] == {"ace": 5000, "bo": 2000}
    feed = Feed()
    await deals.accept(db, deal, await _w(db), feed.log)
    ace, bo = await db.get(ContractDB, "c-ace"), await db.get(ContractDB, "c-bo")
    assert (ace.federation_id, ace.salary_weekly, ace.end_date) == ("away", 5000, "2027-01-01")
    assert (bo.federation_id, bo.salary_weekly, bo.end_date) == ("home", 2000, "2026-09-01")
    assert (await db.get(GameFederationDB, "away")).budget == 90_000  # negative cash: the partner pays
    assert (await db.get(GameFederationDB, "home")).budget == 110_000
    assert deal.status == "completed"
    assert feed.public[0][0] == "wrestlers_traded"


async def test_a_trade_is_checked_again_when_accepted(db):
    await _wrestler(db, "ace", "home")
    deal = await deals.propose_trade(db, await _w(db), "home", "away", ["ace"], [])
    (await db.get(ContractDB, "c-ace")).salary_weekly = 9000
    with pytest.raises(ValueError, match="salary"):
        await deals.accept(db, deal, await _w(db), Feed().log)
    (await db.get(ContractDB, "c-ace")).federation_id = "ai"
    with pytest.raises(ValueError, match="signed to HOME"):
        await deals.accept(db, deal, await _w(db), Feed().log)


async def test_trade_limits(db):
    for n in range(5):
        await _wrestler(db, f"h{n}", "home")
    with pytest.raises(ValueError, match="at least one"):
        await deals.propose_trade(db, await _w(db), "home", "away", [], [])
    with pytest.raises(ValueError, match="at most 3"):
        await deals.propose_trade(db, await _w(db), "home", "away", ["h0", "h1", "h2", "h3"], [])
    with pytest.raises(ValueError, match="signed to AWAY"):
        await deals.propose_trade(db, await _w(db), "home", "away", [], ["h0"])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "deals.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        await _world(db)
        await _wrestler(db, "ace", "home", salary=4000)
        await _wrestler(db, "bo", "away", salary=2000)
        db.add(UserDB(id="u-out", username="out", email="out@example.test", password_hash="x"))
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("home", "away", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_both_promoters_must_say_yes(api):
    client, tokens, sessions = api
    overview = client.get("/game/federations/home/deals", headers=tokens["home"]).json()
    assert [p["federation_id"] for p in overview["partners"]] == ["away"]
    assert overview["partners"][0]["roster"][0]["name"] == "Bo"
    assert "salary_weekly" not in overview["partners"][0]["roster"][0]

    resp = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "trade", "partner_federation_id": "away",
        "trade": {"give_wrestler_ids": ["ace"], "get_wrestler_ids": ["bo"], "cash": 0}})
    assert resp.status_code == 201, resp.text
    deal = resp.json()
    assert deal["can_withdraw"] and not deal["can_answer"]

    assert client.post(f"/game/deals/{deal['id']}/accept", headers=tokens["home"]).status_code == 403
    assert client.post(f"/game/deals/{deal['id']}/accept", headers=tokens["out"]).status_code == 403
    waiting = client.get("/game/federations/away/deals", headers=tokens["away"]).json()
    assert waiting["waiting_on_you"] == 1 and waiting["deals"][0]["can_answer"]
    assert waiting["deals"][0]["trade"]["give"][0]["salary_weekly"] == 4000

    resp = client.post(f"/game/deals/{deal['id']}/accept", headers=tokens["away"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "completed"
    async with sessions() as db:
        assert (await db.get(ContractDB, "c-ace")).federation_id == "away"
        assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(event_type="wrestlers_traded")) or 0) == 1


def test_bad_offers_are_refused(api):
    client, tokens, _ = api
    assert client.get("/game/federations/home/deals", headers=tokens["away"]).status_code == 403
    resp = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "loan", "partner_federation_id": "away", "loan": {"wrestler_id": "ace", "weeks": 9}})
    assert resp.status_code == 422
    resp = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "loan", "partner_federation_id": "ai", "loan": {"wrestler_id": "ace", "weeks": 2}})
    assert resp.status_code == 409
    resp = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "loan", "partner_federation_id": "away"})
    assert resp.status_code == 400


async def test_withdraw_is_for_the_proposer(api):
    client, tokens, sessions = api
    deal = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "loan", "partner_federation_id": "away", "loan": {"wrestler_id": "ace", "weeks": 2}}).json()
    assert client.post(f"/game/deals/{deal['id']}/withdraw", headers=tokens["away"]).status_code == 403
    resp = client.post(f"/game/deals/{deal['id']}/decline", headers=tokens["away"])
    assert resp.json()["status"] == "declined"
    async with sessions() as db:
        assert (await db.scalars(select(PromoterDealDB))).one().status == "declined"


# ---------------------------------------------------------------------------
# Joint supershows
# ---------------------------------------------------------------------------

async def _show(db, sid="big", fed="home", date="2026-04-10"):
    db.add(ShowDB(id=sid, world_id="w", federation_id=fed, name=sid.title(), game_date=date))
    await db.flush()
    return await db.get(ShowDB, sid)


async def _supershow(db, **terms):
    await _show(db)
    deal = await deals.propose_supershow(db, await _w(db), "home", "away", "big", **terms)
    await deals.accept(db, deal, await _w(db), Feed().log)
    await db.flush()
    return deal


async def test_a_supershow_is_on_one_of_the_hosts_upcoming_shows(db):
    await _show(db, "theirs", fed="away")
    await _show(db, "today", date=TODAY)
    await _show(db)
    with pytest.raises(ValueError, match="HOME's upcoming shows"):
        await deals.propose_supershow(db, await _w(db), "home", "away", "theirs")
    with pytest.raises(ValueError, match="at least a day away"):
        await deals.propose_supershow(db, await _w(db), "home", "away", "today")
    with pytest.raises(ValueError, match="10 to 90"):
        await deals.propose_supershow(db, await _w(db), "home", "away", "big", guest_share=95)
    with pytest.raises(ValueError, match="2 to 6"):
        await deals.propose_supershow(db, await _w(db), "home", "away", "big", segments_each=1)
    with pytest.raises(ValueError, match="run by a player"):
        await deals.propose_supershow(db, await _w(db), "home", "ai", "big")
    deal = await deals.propose_supershow(db, await _w(db), "home", "away", "big")
    assert deal.terms["guest_share"] == 50 and deal.terms["segments_each"] == 4
    assert deal.respond_by == "2026-04-08"
    with pytest.raises(ValueError, match="already in a supershow"):
        await deals.propose_supershow(db, await _w(db), "home", "away", "big")
    assert [s["show_id"] for s in (await deals.overview(db, await _w(db), "home"))["shows"]] == []


async def test_an_offer_lapses_before_the_show_date(db):
    await _show(db, date="2026-04-04")
    deal = await deals.propose_supershow(db, await _w(db), "home", "away", "big")
    assert deal.respond_by == "2026-04-04"
    await _day(db, "2026-04-04")
    assert deal.status == "expired"


async def test_accepting_announces_the_joint_show(db):
    await _show(db)
    deal = await deals.propose_supershow(db, await _w(db), "home", "away", "big", guest_share=40, segments_each=3)
    feed = Feed()
    await deals.accept(db, deal, await _w(db), feed.log)
    assert deal.status == "active" and deal.ends_on == "2026-04-10"
    assert await deals.joint_deal(db, "big") is deal
    assert feed.public[0][0] == "joint_supershow"


async def test_the_gate_splits_once_the_show_has_run(db):
    deal = await _supershow(db, guest_share=40)
    home, away = await db.get(GameFederationDB, "home"), await db.get(GameFederationDB, "away")
    home.weekly_revenue, away.weekly_revenue = 0, 0
    await _day(db, "2026-04-09")
    assert deal.status == "active"
    show = await db.get(ShowDB, "big")
    show.is_completed, show.gate_revenue = True, 50_000
    home.weekly_revenue = 50_000
    feed = await _day(db, "2026-04-10")
    assert deal.status == "completed"
    assert (home.weekly_revenue, away.weekly_revenue) == (30_000, 20_000)
    assert deal.terms["gate"] == 50_000 and deal.terms["guest_cut"] == 20_000
    assert "share is $20,000" in feed.private[0][0]


async def test_a_show_that_never_runs_splits_nothing(db):
    deal = await _supershow(db)
    (await db.get(ShowDB, "big")).is_canceled = True
    await _day(db, "2026-04-10")
    assert deal.status == "void"
    assert (await db.get(GameFederationDB, "away")).weekly_revenue in (0, None)


async def test_each_side_has_its_own_half_of_the_card(db):
    await _supershow(db, segments_each=2)
    show = await db.get(ShowDB, "big")
    for n, side in enumerate(("home", None, "away")):
        db.add(ShowSegmentDB(show_id="big", position=n + 1, segment_type="promo", booked_by_federation_id=side))
    await db.flush()
    assert await deals.segments_booked(db, show, "home") == 2
    assert await deals.segments_booked(db, show, "away") == 1
    with pytest.raises(ValueError, match="half of this joint card is full"):
        await deals.booking_room(db, show, "home")
    await deals.booking_room(db, show, "away")


async def test_joint_supershow_promo_turns_require_the_booking_promoters_npc_roster(api):
    client, tokens, sessions = api
    async with sessions.begin() as db:
        await _supershow(db)
        for wid in ("ace", "bo"):
            (await db.get(GameWrestlerDB, wid)).alignment = "face"
        await _wrestler(db, "player", "away")
        player = await db.get(GameWrestlerDB, "player")
        player.alignment = "face"
        player.is_npc = False

    def book(side, wrestler):
        return client.post("/game/shows/big/promos", headers=tokens[side], params={
            "wrestler_id": wrestler, "turn_wrestler_id": wrestler, "turn_alignment": "heel",
        })

    for side, wrestler in (("away", "ace"), ("home", "bo")):
        resp = book(side, wrestler)
        assert resp.status_code == 400, resp.text
        assert resp.json()["message"] == "Turn wrestler must be on this federation's roster"
    resp = book("away", "player")
    assert resp.status_code == 400, resp.text
    assert resp.json()["message"] == "Booked promo turns are for NPC wrestlers only"
    resp = book("away", "bo")
    assert resp.status_code == 201, resp.text
    assert resp.json()["booked_by_federation_id"] == "away"
    async with sessions.begin() as db:
        await simulate_show(db, await db.get(ShowDB, "big"), await _w(db), Feed().log)
        assert (await db.get(GameWrestlerDB, "bo")).alignment == "heel"
        assert (await db.get(GameWrestlerDB, "ace")).alignment == "face"


async def test_a_joint_supershow_is_booked_by_both_promoters(api):
    client, tokens, sessions = api
    async with sessions.begin() as db:
        await _show(db)
        await _wrestler(db, "cy", "away")
        await _wrestler(db, "dee", "home")
        db.add(ChampionshipDB(id="away-belt", world_id="w", federation_id="away", name="Away Belt",
                              current_holder_id="bo", is_active=True))
    deal = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "supershow", "partner_federation_id": "away",
        "supershow": {"show_id": "big", "segments_each": 2}}).json()
    assert deal["supershow"]["you_host"] and deal["supershow"]["guest_share"] == 50

    match = {"participant_ids": ["bo", "cy"], "match_type": "singles"}
    assert client.post("/game/shows/big/matches", headers=tokens["away"], json=match).status_code == 403
    assert client.post(f"/game/deals/{deal['id']}/accept", headers=tokens["away"]).status_code == 200

    resp = client.post("/game/shows/big/matches", headers=tokens["away"], json={
        **match, "is_title_match": True, "championship_id": "away-belt"})
    assert resp.status_code == 201, resp.text
    guest_segment = resp.json()
    assert guest_segment["booked_by_federation_id"] == "away"
    resp = client.post("/game/shows/big/promos?wrestler_id=bo", headers=tokens["away"])
    assert resp.status_code == 201, resp.text
    resp = client.post("/game/shows/big/promos?wrestler_id=cy", headers=tokens["away"])
    assert resp.status_code == 409 and "full" in resp.text

    resp = client.post("/game/shows/big/matches", headers=tokens["home"],
                       json={"participant_ids": ["ace", "dee"], "match_type": "singles"})
    assert resp.status_code == 201, resp.text
    host_segment = resp.json()
    assert client.post("/game/shows/big/matches", headers=tokens["out"], json=match).status_code == 403

    assert client.delete(f"/game/shows/big/segments/{host_segment['id']}",
                         headers=tokens["away"]).status_code == 403
    assert client.delete(f"/game/shows/big/segments/{guest_segment['id']}",
                         headers=tokens["home"]).status_code == 403
    card = client.get("/game/shows/big/card", headers=tokens["away"]).json()
    assert card["joint"]["guest"]["federation_id"] == "away" and card["joint"]["segments_each"] == 2
    order = [s["id"] for s in card["segments"]]
    assert client.patch("/game/shows/big/card/order", headers=tokens["away"],
                        json={"segment_order": order[::-1]}).status_code == 403
    assert client.delete(f"/game/shows/big/segments/{guest_segment['id']}",
                         headers=tokens["away"]).status_code == 204
