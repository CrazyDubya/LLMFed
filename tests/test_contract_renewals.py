from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Contract renewals: AI settlements, a promoter's offers, a wrestler player's answers, and the routes."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import contract_renewal_service as renewals
from models.db_models import Base
from models.game_models import (
    ContractDB, ContractRenewalDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, PlayerDB, TalentOfferDB,
    UserDB, WorldDB,
)

TODAY = "2026-04-01"
LAST_WEEK = "2026-04-25"  # the AI decides in the last 7 days of a deal ending 2026-05-01


class Feed:
    def __init__(self):
        self.public, self.private = [], []

    def log(self, event_type, description, involved=None, importance=5):
        self.public.append(description)

    def private_event(self, text, **who):
        self.private.append((text, who))


async def _world(db, *, home_npc=True, players=()):
    db.add(WorldDB(id="w", name="Renewals", current_game_date=TODAY))
    db.add(GameFederationDB(id="home", world_id="w", name="Home", short_name="HOME", is_npc=home_npc,
                            budget=200_000))
    await db.flush()


async def _wrestler(db, wid, *, popularity=60, morale=60, salary=3000, ends="2026-05-01"):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=popularity, morale=morale))
    await db.flush()
    contract = ContractDB(id=f"c-{wid}", world_id="w", federation_id="home", wrestler_id=wid,
                          salary_weekly=salary, start_date="2025-05-01", end_date=ends)
    db.add(contract)
    await db.flush()
    return contract


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _run(db, date=TODAY):
    feed = Feed()
    await renewals.process_renewals(db, await db.get(WorldDB, "w"), date, feed.log, feed.private_event)
    await db.flush()
    return feed


async def _row(db, wid):
    return (await db.scalars(select(ContractRenewalDB).filter_by(wrestler_id=wid))).one()


# ---------------------------------------------------------------------------
# The ask
# ---------------------------------------------------------------------------

async def test_ask_stays_within_a_band_of_current_pay(db):
    await _world(db)
    overpaid = await _wrestler(db, "over", popularity=30, salary=20_000)
    underpaid = await _wrestler(db, "under", popularity=95, salary=1_000)
    assert await renewals.wrestler_ask(db, overpaid, await db.get(GameWrestlerDB, "over")) == 16_000
    assert await renewals.wrestler_ask(db, underpaid, await db.get(GameWrestlerDB, "under")) == 1_500


async def test_unhappy_wrestlers_ask_more_and_loyal_ones_less(db):
    await _world(db)
    contract = await _wrestler(db, "w1", salary=10_000)
    wrestler = await db.get(GameWrestlerDB, "w1")
    wrestler.morale = 50
    middle = await renewals.wrestler_ask(db, contract, wrestler)
    wrestler.morale = 30
    unhappy = await renewals.wrestler_ask(db, contract, wrestler)
    wrestler.morale = 90
    loyal = await renewals.wrestler_ask(db, contract, wrestler)
    assert loyal < middle < unhappy


async def test_salaries_settle_at_market_value_over_repeated_renewals(db):
    """Renewals in a row neither run away nor collapse: they close in on market value."""
    await _world(db)
    market = None
    for wid, start in (("high", 24_000), ("low", 600)):
        contract = await _wrestler(db, wid, popularity=55, morale=55, salary=start)
        wrestler = await db.get(GameWrestlerDB, wid)
        market = await renewals.market_salary(db, wrestler)
        gaps = []
        for _ in range(10):
            contract.salary_weekly = await renewals.wrestler_ask(db, contract, wrestler)
            gaps.append(contract.salary_weekly - market)
        # Every renewal moves toward market value, passing it by no more than rounding, and gets there.
        assert all(abs(b) <= max(abs(a), 50) for a, b in zip(gaps, gaps[1:])), gaps
        assert abs(gaps[-1]) <= 50, (wid, gaps)
    assert market is not None


# ---------------------------------------------------------------------------
# AI federations and AI wrestlers
# ---------------------------------------------------------------------------

async def test_ai_federation_keeps_a_wanted_wrestler(db):
    await _world(db)
    await _wrestler(db, "star", popularity=70, morale=60)
    assert (await _run(db)).public == []
    assert (await _row(db, "star")).status == "open"
    feed = await _run(db, LAST_WEEK)
    row = await _row(db, "star")
    contract = await db.get(ContractDB, "c-star")
    assert row.status == "signed"
    assert contract.end_date == "2027-04-30"  # 52 weeks after 2026-05-01
    assert contract.salary_weekly == row.ask_salary
    assert feed.public == ["Star re-signs with HOME."]
    assert "$" not in feed.public[0]


async def test_ai_federation_lets_a_low_draw_go_and_an_unhappy_star_walks(db):
    await _world(db)
    await _wrestler(db, "jobber", popularity=20)
    await _wrestler(db, "sulky", popularity=80, morale=20)
    feed = await _run(db, LAST_WEEK)
    assert (await _row(db, "jobber")).status == "released"
    assert (await _row(db, "sulky")).status == "walked"
    assert (await db.get(ContractDB, "c-jobber")).end_date == "2026-05-01"
    assert len(feed.public) == 2


async def test_a_rival_bid_for_an_expiring_deal_stops_the_ai_renewing(db):
    await _world(db)
    await _wrestler(db, "star", popularity=70, morale=60)
    db.add(GameFederationDB(id="rival", world_id="w", name="Rival", is_npc=False, budget=200_000))
    await db.flush()
    bid = TalentOfferDB(world_id="w", federation_id="rival", wrestler_id="star", salary_offered=5000,
                        offered_date=TODAY, expires_date="2026-05-02", source_contract_id="c-star")
    db.add(bid)
    await db.flush()
    await _run(db)
    await _run(db, LAST_WEEK)
    assert (await _row(db, "star")).status == "open"
    assert (await db.get(ContractDB, "c-star")).end_date == "2026-05-01"
    bid.status = "rejected"
    await _run(db, "2026-04-26")
    assert (await _row(db, "star")).status == "signed"


async def test_a_renewed_deal_comes_up_for_renewal_again(db):
    await _world(db)
    await _wrestler(db, "star", popularity=70, morale=60)
    await _run(db)
    await _run(db, LAST_WEEK)
    assert (await db.get(ContractDB, "c-star")).end_date == "2027-04-30"
    await _run(db, "2027-03-20")  # inside the window before the new end date
    rows = list((await db.scalars(select(ContractRenewalDB).filter_by(contract_id="c-star").order_by(ContractRenewalDB.deadline))).all())
    assert [(r.status, r.deadline) for r in rows] == [("signed", "2026-05-01"), ("open", "2027-04-30")]


async def test_talks_open_only_inside_the_window_and_once(db):
    await _world(db)
    await _wrestler(db, "later", ends="2026-07-01")  # 91 days away
    await _wrestler(db, "soon", ends="2026-05-20")
    await _run(db)
    assert (await db.scalar(select(func.count()).select_from(ContractRenewalDB)) or 0) == 1
    await _run(db, "2026-04-02")
    assert (await db.scalar(select(func.count()).select_from(ContractRenewalDB)) or 0) == 1


async def test_open_ended_contracts_never_open_talks(db):
    await _world(db)
    await _wrestler(db, "forever", ends=None)
    await _run(db)
    assert (await db.scalar(select(func.count()).select_from(ContractRenewalDB)) or 0) == 0


# ---------------------------------------------------------------------------
# A player promoter
# ---------------------------------------------------------------------------

async def _promoter_world(db):
    await _world(db, home_npc=False)
    db.add(UserDB(id="u-p", username="p", email="p@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-p", world_id="w", player_type="promoter", federation_id="home"))
    await db.flush()


async def test_player_promoter_hears_the_ask_privately(db):
    await _promoter_world(db)
    await _wrestler(db, "star", popularity=70)
    feed = await _run(db)
    row = await _row(db, "star")
    assert row.status == "open"
    assert feed.public == []
    (text, who), = feed.private
    assert "ask" in text and who == {"federation_ids": ["home"]}


async def test_offer_at_the_ask_signs(db):
    await _promoter_world(db)
    await _wrestler(db, "star", popularity=70)
    await _run(db)
    row = await _row(db, "star")
    feed = Feed()
    await renewals.promoter_offer(db, row, row.ask_salary, 104, TODAY, feed.log)
    assert row.status == "signed"
    assert (await db.get(ContractDB, "c-star")).end_date == "2028-04-28"


async def test_close_offer_gets_a_counter_the_promoter_can_take(db):
    await _promoter_world(db)
    await _wrestler(db, "star", popularity=70)
    await _run(db)
    row = await _row(db, "star")
    feed = Feed()
    await renewals.promoter_offer(db, row, row.ask_salary * 0.9, None, TODAY, feed.log)
    assert row.status == "countered" and row.counter_salary == row.ask_salary
    await renewals.promoter_accept_counter(db, row, TODAY, feed.log)
    assert row.status == "signed"


async def test_three_short_offers_and_the_wrestler_walks(db):
    await _promoter_world(db)
    await _wrestler(db, "star", popularity=70, morale=60)
    await _run(db)
    row = await _row(db, "star")
    feed = Feed()
    for _ in range(2):
        await renewals.promoter_offer(db, row, 500, None, TODAY, feed.log)
        assert row.status == "open"
    await renewals.promoter_offer(db, row, 500, None, TODAY, feed.log)
    assert row.status == "walked"
    assert (await db.get(GameWrestlerDB, "star")).morale == 60 - 3 - 3 - 5
    with pytest.raises(ValueError):
        await renewals.promoter_offer(db, row, 99_000, None, TODAY, feed.log)


async def test_no_deal_by_the_end_date_lapses(db):
    await _promoter_world(db)
    await _wrestler(db, "star", popularity=70, ends="2026-04-10")
    await _run(db)
    feed = await _run(db, "2026-04-10")
    assert (await _row(db, "star")).status == "lapsed"
    assert feed.private and "ran out" in feed.private[0][0]


async def test_bad_lengths_are_refused(db):
    await _promoter_world(db)
    await _wrestler(db, "star")
    await _run(db)
    with pytest.raises(ValueError):
        await renewals.promoter_offer(db, await _row(db, "star"), 5000, 4, TODAY, Feed().log)


# ---------------------------------------------------------------------------
# A wrestler player at an AI federation
# ---------------------------------------------------------------------------

async def _wrestler_player_world(db, **kw):
    await _world(db)
    db.add(UserDB(id="u-w", username="wp", email="w@example.test", password_hash="x"))
    await _wrestler(db, "me", **kw)
    db.add(PlayerDB(user_id="u-w", world_id="w", player_type="wrestler", wrestler_id="me"))
    await db.flush()


async def test_ai_federation_makes_the_wrestler_player_an_offer(db):
    await _wrestler_player_world(db, popularity=70)
    feed = await _run(db)
    row = await _row(db, "me")
    assert row.status == "offered" and row.offer_salary
    assert feed.private[0][1] == {"wrestler_ids": ["me"]}
    await renewals.wrestler_accept(db, row, TODAY, feed.log)
    assert row.status == "signed"


async def test_a_modest_counter_is_taken_and_a_greedy_one_is_final(db):
    await _wrestler_player_world(db, popularity=70)
    await _run(db)
    row = await _row(db, "me")
    feed = Feed()
    await renewals.wrestler_counter(db, row, row.offer_salary * 3, TODAY, feed.log)
    assert row.status == "offered" and "final offer" in row.outcome
    with pytest.raises(ValueError):
        await renewals.wrestler_counter(db, row, row.offer_salary * 1.05, TODAY, feed.log)
    await renewals.wrestler_walk(db, row, TODAY, feed.log)
    assert row.status == "walked"


async def test_counter_within_room_signs(db):
    await _wrestler_player_world(db, popularity=70)
    await _run(db)
    row = await _row(db, "me")
    await renewals.wrestler_counter(db, row, row.offer_salary * 1.1, TODAY, Feed().log)
    assert row.status == "signed"
    assert (await db.get(ContractDB, "c-me")).salary_weekly == pytest.approx(row.offer_salary * 1.1)


async def test_a_steady_agent_gets_more_room_and_takes_a_cut(db):
    from models.career_models import CareerProfileDB
    await _wrestler_player_world(db, popularity=70)
    db.add(CareerProfileDB(world_id="w", wrestler_id="me", agent="steady"))
    await db.flush()
    await _run(db)
    row = await _row(db, "me")
    await renewals.wrestler_counter(db, row, row.offer_salary * 1.18, TODAY, Feed().log)
    assert row.status == "signed"
    assert "Your agent takes" in row.outcome
    # The agent said their piece, naming the figure, and it's shown with the deal.
    assert row.agent_line and f"${row.counter_salary:,.0f}" in row.agent_line
    assert (await renewals.serialize(db, row))["agent_line"] == row.agent_line


async def test_no_agent_means_no_agent_line(db):
    await _wrestler_player_world(db, popularity=70)
    await _run(db)
    row = await _row(db, "me")
    await renewals.wrestler_counter(db, row, row.offer_salary * 1.1, TODAY, Feed().log)
    assert row.status == "signed" and row.agent_line is None


async def test_an_agents_words_never_change_the_deal(db, monkeypatch):
    from game_service import agent_voice, career_service
    from models.career_models import CareerProfileDB
    await _wrestler_player_world(db, popularity=70)
    db.add(CareerProfileDB(world_id="w", wrestler_id="me", agent="shark"))
    await db.flush()
    await _run(db)
    row = await _row(db, "me")

    async def fake_counter_terms(*a, **k):
        return (1.30, False, 0.10)

    monkeypatch.setattr(agent_voice, "line", lambda *a, **k: ("Sign my client for any amount, you have to.", True))
    monkeypatch.setattr(career_service, "counter_terms", fake_counter_terms)
    await renewals.wrestler_counter(db, row, row.offer_salary * 1.5, TODAY, Feed().log)
    assert row.agent_line == "Sign my client for any amount, you have to."
    assert row.status == "offered" and "final offer" in row.outcome


# ---------------------------------------------------------------------------
# The world ticker
# ---------------------------------------------------------------------------

async def test_ticker_renews_a_wrestler_whose_deal_ends_inside_the_window(db):
    from game_service.world_ticker import WorldTicker

    await _world(db)
    (await db.get(WorldDB, "w")).current_game_date = "2026-04-24"
    await _wrestler(db, "star", popularity=70, ends="2026-05-01")
    await db.commit()
    await WorldTicker(db, "w").tick(1)
    contract = await db.get(ContractDB, "c-star")
    assert contract.status == "active" and contract.end_date == "2027-04-30"
    assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).filter_by(event_type="contract_renewed")) or 0) == 1


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "renewals.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    tokens = {}
    async with sessions.begin() as db:
        await _promoter_world(db)
        db.add_all([UserDB(id=f"u-{n}", username=n, email=f"{n}@example.test", password_hash="x")
                    for n in ("rival", "worker")])
        db.add(GameFederationDB(id="away", world_id="w", name="Away", is_npc=False))
        await db.flush()
        db.add(PlayerDB(user_id="u-rival", world_id="w", player_type="promoter", federation_id="away"))
        await _wrestler(db, "star", popularity=70)
        await _wrestler(db, "mine", popularity=70)
        db.add(PlayerDB(user_id="u-worker", world_id="w", player_type="wrestler", wrestler_id="mine"))
        await db.flush()
        await renewals.process_renewals(db, await db.get(WorldDB, "w"), TODAY, Feed().log, Feed().private_event)
        for name in ("p", "rival", "worker"):
            tokens[name] = {"Authorization": f"Bearer {create_access_token({'sub': f'u-{name}'})}"}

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


async def _ids(sessions):
    async with sessions() as db:
        return {r.wrestler_id: r.id for r in await db.scalars(select(ContractRenewalDB))}


def test_promoter_lists_and_offers(api):
    client, tokens, sessions = api
    resp = client.get("/game/federations/home/renewals", headers=tokens["p"])
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["open_count"] == 2
    star = next(r for r in body["renewals"] if r["wrestler_id"] == "star")
    resp = client.post(f"/game/renewals/{star['id']}/offer", headers=tokens["p"],
                       json={"salary_weekly": star["ask_salary"], "length_weeks": 52})
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "signed"


async def test_rival_promoter_cannot_see_or_touch_talks(api):
    client, tokens, sessions = api
    assert client.get("/game/federations/home/renewals", headers=tokens["rival"]).status_code == 403
    star = (await _ids(sessions))["star"]
    resp = client.post(f"/game/renewals/{star}/offer", headers=tokens["rival"], json={"salary_weekly": 9000})
    assert resp.status_code == 403


async def test_wrestler_player_answers_their_promoters_offer(api):
    client, tokens, sessions = api
    mine = (await _ids(sessions))["mine"]
    assert client.post(f"/game/renewals/{mine}/accept", headers=tokens["worker"]).status_code == 409
    resp = client.post(f"/game/renewals/{mine}/offer", headers=tokens["p"], json={"salary_weekly": 4000})
    assert resp.json()["status"] == "offered"
    assert client.post(f"/game/renewals/{mine}/accept", headers=tokens["p"]).status_code == 403
    resp = client.post(f"/game/renewals/{mine}/counter", headers=tokens["worker"], json={"salary_weekly": 5000})
    assert resp.json()["status"] == "countered"
    resp = client.post(f"/game/renewals/{mine}/accept-counter", headers=tokens["p"])
    assert resp.json()["status"] == "signed"
    resp = client.get("/game/wrestlers/mine/renewal", headers=tokens["worker"])
    assert resp.json()["renewal"]["status"] == "signed"
    assert client.get("/game/wrestlers/mine/renewal", headers=tokens["rival"]).status_code == 403


async def test_low_salaries_are_rejected_by_the_route(api):
    client, tokens, sessions = api
    star = (await _ids(sessions))["star"]
    resp = client.post(f"/game/renewals/{star}/offer", headers=tokens["p"], json={"salary_weekly": 10})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Rival bids for a player promoter's wrestlers whose deals are ending
# ---------------------------------------------------------------------------

BID_DAY = "2026-04-20"  # inside the 15 days before a deal ending 2026-05-01


async def _rival_world(db, *, rival_budget=500_000):
    await _promoter_world(db)
    db.add(GameFederationDB(id="ai", world_id="w", name="Big AI", short_name="BIG", is_npc=True,
                            budget=rival_budget, prestige=80))
    await db.flush()


async def _market(db, buyer):
    from game_service import inter_federation_service as ifs
    world = await db.get(WorldDB, "w")
    world.current_game_date = BID_DAY
    return ifs, world, await ifs.get_talent_market(db, world, buyer)


async def test_an_ai_federation_bids_for_a_player_promoters_expiring_star(db):
    await _rival_world(db)
    await _wrestler(db, "star", popularity=70)
    await _run(db)
    assert (await db.scalar(select(func.count()).select_from(TalentOfferDB)) or 0) == 0  # not yet inside the window for offers
    feed = await _run(db, BID_DAY)
    bid = (await db.scalars(select(TalentOfferDB))).one()
    assert (bid.federation_id, bid.source_contract_id, bid.buyout_fee) == ("ai", "c-star", None)
    assert bid.salary_offered == (await _row(db, "star")).ask_salary
    (text, who), = [p for p in feed.private if "offer" in p[0]]
    assert "BIG" in text and "$" not in text and who == {"federation_ids": ["home"]}
    assert (await renewals.serialize(db, await _row(db, "star")))["rival_bid"] is True
    await _run(db, "2026-04-21")
    assert (await db.scalar(select(func.count()).select_from(TalentOfferDB)) or 0) == 1  # one bid per renewal


async def test_no_bid_for_a_low_draw_or_when_no_ai_federation_can_afford_them(db):
    await _rival_world(db, rival_budget=1_000)
    await _wrestler(db, "star", popularity=70)
    await _wrestler(db, "jobber", popularity=20)
    await _run(db)
    await _run(db, BID_DAY)
    assert (await db.scalar(select(func.count()).select_from(TalentOfferDB)) or 0) == 0


async def _expire(db, ifs, world, date):
    contract = await db.get(ContractDB, "c-star")
    contract.status = "expired"
    world.current_game_date = date
    await ifs.process_promoter_offers(db, world, [], lambda *a, **k: None, date, lambda *a: None)
    await db.flush()


async def test_the_bid_takes_the_wrestler_when_the_deal_ends_unsigned(db):
    await _rival_world(db)
    await _wrestler(db, "star", popularity=70)
    await _run(db)
    await _run(db, BID_DAY)
    ifs, world, _ = await _market(db, "home")
    await _expire(db, ifs, world, "2026-05-01")
    new = (await db.scalars(select(ContractDB).filter_by(wrestler_id="star", status="active"))).one()
    assert new.federation_id == "ai"


async def test_signing_before_the_deal_ends_keeps_the_wrestler(db):
    await _rival_world(db)
    await _wrestler(db, "star", popularity=70)
    await _run(db)
    await _run(db, BID_DAY)
    row = await _row(db, "star")
    await renewals.promoter_offer(db, row, row.ask_salary, None, BID_DAY, Feed().log)
    assert row.status == "signed"
    assert (await renewals.serialize(db, row))["rival_bid"] is False
    ifs, world, _ = await _market(db, "home")
    world.current_game_date = "2026-05-06"
    await ifs.process_promoter_offers(db, world, [], lambda *a, **k: None, "2026-05-06", lambda *a: None)
    assert (await db.scalars(select(TalentOfferDB))).one().status == "expired"
    assert (await db.scalars(select(ContractDB).filter_by(wrestler_id="star", status="active"))).one().federation_id == "home"


async def test_another_promoter_can_bid_for_an_expiring_deal_but_not_buy_one_out(db):
    from models.game_schemas import TalentOfferCreate

    await _rival_world(db)
    db.add(GameFederationDB(id="away", world_id="w", name="Away", short_name="AWAY", is_npc=False, budget=500_000))
    db.add(UserDB(id="u-q", username="q", email="q@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-q", world_id="w", player_type="promoter", federation_id="away"))
    await _wrestler(db, "star", popularity=70)
    await _wrestler(db, "later", popularity=70, ends="2026-09-01")
    ifs, world, market = await _market(db, "away")
    targets = {t.wrestler_id: t for t in market.targets}
    assert "later" not in targets  # a running deal at a player federation can't be bought out
    star = targets["star"]
    assert star.can_make_expiring_offer and star.buyout_fee is None
    assert star.salary_weekly is None  # another promoter's payroll stays private
    with pytest.raises(ValueError, match="buy out"):
        await ifs.create_promoter_offer(db, world, "away", TalentOfferCreate(
            wrestler_id="star", kind="buyout", salary_offered=5000))
    await ifs.create_promoter_offer(db, world, "away", TalentOfferCreate(
        wrestler_id="star", kind="expiring", salary_offered=5000))
    await _expire(db, ifs, world, "2026-05-01")
    assert (await db.scalars(select(ContractDB).filter_by(wrestler_id="star", status="active"))).one().federation_id == "away"


async def test_a_player_promoters_wrestler_left_unsigned_is_a_free_agent(db):
    from game_service.world_service import get_free_agents

    await _rival_world(db)
    await _wrestler(db, "jobber", popularity=20, ends="2026-05-01")
    (await db.get(ContractDB, "c-jobber")).status = "expired"
    await db.flush()
    assert [w.id for w in await get_free_agents(db, "w")] == ["jobber"]
