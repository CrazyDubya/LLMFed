from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""League rules in a shared world: salary cap, roster limits, trade deadline, host veto, and the log."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import career_asks, contract_renewal_service as renewals, league_rules
from game_service import promoter_deal_service as deals
from game_service.intent_service import create_intent
from game_service.player_action_handler import PlayerActionHandler
from models.db_models import Base
from models.game_models import (
    ContractDB, ContractRenewalDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, PlayerDB,
    PromoterDealDB, UserDB, WorldDB,
)
from tests.test_promoter_deals import Feed

TODAY = "2026-04-01"


async def _world(db, *, shared=True, host="u-host"):
    db.add(WorldDB(id="w", name="League", current_game_date=TODAY, is_multiplayer=shared, host_user_id=host))
    for fid, npc in (("home", False), ("away", False), ("third", False), ("ai", True)):
        db.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                budget=100_000))
    await db.flush()
    for user, fid in (("u-host", "home"), ("u-away", "away"), ("u-third", "third")):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        await db.flush()
        db.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    await db.flush()


async def _wrestler(db, wid, fed=None, *, salary=3000):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title()))
    await db.flush()
    if fed:
        db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                          salary_weekly=salary, start_date="2026-01-01", end_date="2027-01-01"))
        await db.flush()


async def _roster(db, fed, n, salary=3000, prefix=None):
    for i in range(n):
        await _wrestler(db, f"{prefix or fed}{i}", fed, salary=salary)


async def _session(shared=True):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    await _world(session, shared=shared)
    return engine, session


@pytest.fixture
async def db():
    engine, session = await _session()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _w(db):
    return await db.get(WorldDB, "w")


async def _set(db, **rules):
    if "roster_max" in rules:
        rules.setdefault("roster_min", 0)
    league_rules.configure(await _w(db), **rules)
    await db.flush()


async def _sign(db, wrestler_id, fed="home", salary=3000):
    return await PlayerActionHandler(db, await _w(db), Feed().log)._action_sign_wrestler(
        {"wrestler_id": wrestler_id, "federation_id": fed, "salary_weekly": salary})


# -- the rules themselves --------------------------------------------------------------------

async def test_solo_worlds_have_no_rules_and_shared_worlds_start_with_defaults():
    engine, session = await _session(shared=False)
    try:
        assert league_rules.rules(await _w(session))["on"] is False
        with pytest.raises(ValueError, match="multiplayer"):
            league_rules.configure(await _w(session), salary_cap=1)
        await _roster(session, "home", 25)
        await _wrestler(session, "free")
        await _sign(session, "free", salary=1_000_000)  # nothing stops a solo promoter
    finally:
        await session.close()
        await engine.dispose()


async def test_defaults_and_configure(db):
    assert league_rules.rules(await _w(db)) == league_rules.DEFAULTS
    await _set(db, salary_cap=None, deadline="2-29", roster_max="12")
    rules = league_rules.rules(await _w(db))
    assert rules["salary_cap"] is None and rules["deadline"] == "02-29" and rules["roster_max"] == 12
    for bad, match in (({"roster_min": 30}, "fewest"), ({"deadline": "13-40"}, "month and day"),
                       ({"salary_cap": -5}, "between"), ({"nope": 1}, "Unknown")):
        with pytest.raises(ValueError, match=match):
            league_rules.configure(await _w(db), **bad)


# -- signings, raises and releases -----------------------------------------------------------

async def test_salary_cap_and_roster_max_stop_signings(db):
    await _set(db, salary_cap=10_000, roster_max=3)
    await _roster(db, "home", 2, salary=4000)
    await _wrestler(db, "pricey")
    with pytest.raises(league_rules.LeagueRuleError, match=r"\$14,000 a week, over the \$10,000 cap"):
        await _sign(db, "pricey", salary=6000)
    await _sign(db, "pricey", salary=2000)  # exactly at the cap is fine
    await _wrestler(db, "fourth")
    with pytest.raises(league_rules.LeagueRuleError, match="would have 4 wrestlers, and the most is 3"):
        await _sign(db, "fourth", salary=0)
    # AI promotions aren't bound.
    await _roster(db, "ai", 5, salary=9000)
    await _sign(db, "fourth", fed="ai", salary=9000)


async def test_renewal_raise_over_the_cap_is_refused_but_a_cut_is_fine(db):
    await _set(db, salary_cap=10_000)
    await _roster(db, "home", 2, salary=4000)
    renewal = ContractRenewalDB(world_id="w", contract_id="c-home0", wrestler_id="home0", federation_id="home",
                                status="open", current_salary=4000, ask_salary=9000, opened_date=TODAY,
                                deadline="2027-01-01")
    db.add(renewal)
    await db.flush()
    with pytest.raises(league_rules.LeagueRuleError, match="over the"):
        await renewals.promoter_offer(db, renewal, 8000, 52, TODAY, Feed().log)
    assert renewal.offer_salary is None or renewal.offer_salary != 8000
    await league_rules.check(db, await _w(db), "home", add_salary=-500)  # paying less never breaks the cap


async def test_career_asks_respect_the_cap_and_roster_minimum(db):
    await _set(db, salary_cap=8_050, roster_min=2)
    await _roster(db, "home", 2, salary=4000)
    wrestler = await db.get(GameWrestlerDB, "home0")
    raise_ask = await create_intent(db, "w", "home0", "raise_request", TODAY, federation_id="home",
                              payload={}, enforce_caps=False)
    with pytest.raises(league_rules.LeagueRuleError, match="cap"):
        await career_asks.grant(db, raise_ask, wrestler, TODAY)
    assert (await db.get(ContractDB, "c-home0")).salary_weekly == 4000
    release = await create_intent(db, "w", "home0", "release_request", TODAY, federation_id="home",
                            payload={}, enforce_caps=False)
    with pytest.raises(league_rules.LeagueRuleError, match="down to 1 wrestlers, and the fewest is 2"):
        await career_asks.grant(db, release, wrestler, TODAY)


# -- trades, loans, the deadline and the host veto ------------------------------------------

async def test_trades_check_both_sides_and_the_deadline(db):
    await _set(db, salary_cap=12_000, roster_min=1, roster_max=3)
    await _roster(db, "home", 2, salary=3000)
    await _roster(db, "away", 1, salary=9000)
    with pytest.raises(league_rules.LeagueRuleError, match="HOME's payroll would be"):
        await deals.propose_trade(db, await _w(db), "home", "away", [], ["away0"])
    with pytest.raises(league_rules.LeagueRuleError, match="AWAY would be down to 0"):
        await deals.propose_trade(db, await _w(db), "away", "home", ["away0"], [])
    deal = await deals.propose_trade(db, await _w(db), "home", "away", ["home0"], [])
    (await _w(db)).current_game_date = "2026-11-02"
    with pytest.raises(league_rules.LeagueRuleError, match=r"trade deadline \(Nov 1\) has passed"):
        await deals.accept(db, deal, await _w(db), Feed().log)
    (await _w(db)).current_game_date = "2027-01-01"  # open again in the new year
    await deals.accept(db, deal, await _w(db), Feed().log)
    assert deal.status == "completed"


async def test_loan_counts_where_the_wrestler_is(db):
    await _set(db, roster_max=2)
    await _roster(db, "home", 2)
    await _roster(db, "away", 2)
    with pytest.raises(league_rules.LeagueRuleError, match="HOME would have 3"):
        await deals.propose_loan(db, await _w(db), "away", "home", "away0", 2)
    await _set(db, roster_max=3)
    deal = await deals.propose_loan(db, await _w(db), "home", "away", "home0", 2)
    await _set(db, roster_max=2)
    with pytest.raises(league_rules.LeagueRuleError, match="AWAY would have 3"):
        await deals.accept(db, deal, await _w(db), Feed().log)


async def test_host_veto(db):
    await _set(db, host_veto=True)
    await _roster(db, "home", 5)
    await _roster(db, "away", 5)
    await _roster(db, "third", 5)
    feed = Feed()
    # Between two other promoters: waits for the host.
    deal = await deals.propose_trade(db, await _w(db), "away", "third", ["away0"], ["third0"])
    await deals.accept(db, deal, await _w(db), feed.log)
    assert deal.status == "awaiting_host"
    assert (await db.get(ContractDB, "c-away0")).federation_id == "away"
    assert (await deals.serialize(db, deal, "away"))["waiting_on_host"]
    # The wrestlers stay locked while it waits.
    with pytest.raises(ValueError):
        await deals.propose_trade(db, await _w(db), "away", "home", ["away0"], [])
    await deals.host_decide(db, deal, await _w(db), False, feed.log)
    assert deal.status == "vetoed" and (await db.get(ContractDB, "c-away0")).federation_id == "away"

    deal = await deals.propose_trade(db, await _w(db), "away", "third", ["away0"], ["third0"])
    await deals.accept(db, deal, await _w(db), feed.log)
    await deals.host_decide(db, deal, await _w(db), True, feed.log)
    assert deal.status == "completed" and (await db.get(ContractDB, "c-away0")).federation_id == "third"
    assert deal.outcome.endswith("The host approved it.")

    # The host's own deals don't wait.
    own = await deals.propose_trade(db, await _w(db), "home", "away", ["home0"], [])
    await deals.accept(db, own, await _w(db), feed.log)
    assert own.status == "completed"
    kinds = [k for k, _ in feed.public]
    assert "deal_vetoed" in kinds and "deal_approved" in kinds


async def test_a_host_who_says_nothing_lets_it_through(db):
    await _set(db, host_veto=True)
    await _roster(db, "away", 5)
    await _roster(db, "third", 5)
    deal = await deals.propose_loan(db, await _w(db), "away", "third", "away0", 2)
    feed = Feed()
    await deals.accept(db, deal, await _w(db), feed.log)
    await deals.process_deals(db, await _w(db), "2026-04-03", feed.log, feed.private_event)
    assert deal.status == "awaiting_host"
    await deals.process_deals(db, await _w(db), "2026-04-04", feed.log, feed.private_event)
    assert deal.status == "active"
    assert "No word from the host in time" in feed.private[-1][0]


async def test_log_has_league_moves_only(db):
    db.add_all([
        GameNarrativeLogDB(world_id="w", game_date="2026-03-01", tick=1, event_type="signing",
                           description="Ace signed with HOME", involved_entities=["ace", "home"]),
        GameNarrativeLogDB(world_id="w", game_date="2026-03-02", tick=2, event_type="talent_signing",
                           description="An AI signing", involved_entities=["x", "ai"]),
        GameNarrativeLogDB(world_id="w", game_date="2026-03-03", tick=3, event_type="match_result",
                           description="Not a move", involved_entities=["home"]),
    ])
    await db.flush()
    assert await league_rules.log(db, await _w(db)) == [
        {"date": "2026-03-01", "kind": "signing", "text": "Ace signed with HOME", "federation_ids": ["home"]}]


# -- routes ------------------------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "league.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        await _world(db)
        await _roster(db, "home", 2, salary=5000)
        await _roster(db, "away", 2)
        await _roster(db, "third", 2)
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("host", "away", "third")}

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


async def test_league_page_and_host_controls(api):
    client, tokens, sessions = api
    page = client.get("/game/worlds/w/league", headers=tokens["away"]).json()
    assert page["shared"] and page["rules"]["on"] and not page["is_host"]
    teams = {t["federation_id"]: t for t in page["teams"]}
    assert teams["away"]["payroll"] == 6000 and teams["away"]["cap_room"] == 54_000
    assert teams["home"]["payroll"] is None and teams["home"]["roster"] == 2  # rivals' payroll stays hidden

    assert client.put("/game/worlds/w/league", headers=tokens["away"], json={"host_veto": True}).status_code == 403
    resp = client.put("/game/worlds/w/league", headers=tokens["host"], json={"host_veto": True, "salary_cap": None})
    assert resp.status_code == 200, resp.text
    assert resp.json()["rules"]["host_veto"] and resp.json()["rules"]["salary_cap"] is None
    bad = client.put("/game/worlds/w/league", headers=tokens["host"], json={"roster_min": 50, "roster_max": 10})
    assert bad.status_code == 400

    deal = client.post("/game/federations/away/deals", headers=tokens["away"], json={
        "kind": "trade", "partner_federation_id": "third",
        "trade": {"give_wrestler_ids": ["away0"], "get_wrestler_ids": ["third0"], "cash": 0}}).json()
    accepted = client.post(f"/game/deals/{deal['id']}/accept", headers=tokens["third"]).json()
    assert accepted["status"] == "awaiting_host" and accepted["waiting_on_host"]
    waiting = client.get("/game/worlds/w/league", headers=tokens["host"]).json()["awaiting_host"]
    assert waiting == [{"id": deal["id"], "kind": "trade", "agreed_on": TODAY, "proposer": "AWAY",
                        "partner": "THIRD", "trade": {"give": ["Away0"], "get": ["Third0"], "cash": 0}}]
    assert client.post(f"/game/deals/{deal['id']}/host", headers=tokens["away"],
                       json={"approve": True}).status_code == 404
    decided = client.post(f"/game/deals/{deal['id']}/host", headers=tokens["host"], json={"approve": False})
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "vetoed" and decided.json()["awaiting_host"] == []
    log = client.get("/game/worlds/w/league", headers=tokens["third"]).json()["log"]
    assert log[0]["kind"] == "deal_vetoed"
    async with sessions() as db:
        assert (await db.get(PromoterDealDB, deal["id"])).status == "vetoed"
