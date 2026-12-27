"""League rules in a shared world: salary cap, roster limits, trade deadline, host veto, and the log."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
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


def _world(db, *, shared=True, host="u-host"):
    db.add(WorldDB(id="w", name="League", current_game_date=TODAY, is_multiplayer=shared, host_user_id=host))
    for fid, npc in (("home", False), ("away", False), ("third", False), ("ai", True)):
        db.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                budget=100_000))
    db.flush()
    for user, fid in (("u-host", "home"), ("u-away", "away"), ("u-third", "third")):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        db.flush()
        db.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    db.flush()


def _wrestler(db, wid, fed=None, *, salary=3000):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title()))
    db.flush()
    if fed:
        db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                          salary_weekly=salary, start_date="2026-01-01", end_date="2027-01-01"))
        db.flush()


def _roster(db, fed, n, salary=3000, prefix=None):
    for i in range(n):
        _wrestler(db, f"{prefix or fed}{i}", fed, salary=salary)


def _session(shared=True):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    _world(session, shared=shared)
    return engine, session


@pytest.fixture
def db():
    engine, session = _session()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _w(db):
    return db.get(WorldDB, "w")


def _set(db, **rules):
    if "roster_max" in rules:
        rules.setdefault("roster_min", 0)
    league_rules.configure(_w(db), **rules)
    db.flush()


def _sign(db, wrestler_id, fed="home", salary=3000):
    return PlayerActionHandler(db, _w(db), Feed().log)._action_sign_wrestler(
        {"wrestler_id": wrestler_id, "federation_id": fed, "salary_weekly": salary})


# -- the rules themselves --------------------------------------------------------------------

def test_solo_worlds_have_no_rules_and_shared_worlds_start_with_defaults():
    engine, session = _session(shared=False)
    try:
        assert league_rules.rules(_w(session))["on"] is False
        with pytest.raises(ValueError, match="multiplayer"):
            league_rules.configure(_w(session), salary_cap=1)
        _roster(session, "home", 25)
        _wrestler(session, "free")
        _sign(session, "free", salary=1_000_000)  # nothing stops a solo promoter
    finally:
        session.close()
        engine.dispose()


def test_defaults_and_configure(db):
    assert league_rules.rules(_w(db)) == league_rules.DEFAULTS
    _set(db, salary_cap=None, deadline="2-29", roster_max="12")
    rules = league_rules.rules(_w(db))
    assert rules["salary_cap"] is None and rules["deadline"] == "02-29" and rules["roster_max"] == 12
    for bad, match in (({"roster_min": 30}, "fewest"), ({"deadline": "13-40"}, "month and day"),
                       ({"salary_cap": -5}, "between"), ({"nope": 1}, "Unknown")):
        with pytest.raises(ValueError, match=match):
            league_rules.configure(_w(db), **bad)


# -- signings, raises and releases -----------------------------------------------------------

def test_salary_cap_and_roster_max_stop_signings(db):
    _set(db, salary_cap=10_000, roster_max=3)
    _roster(db, "home", 2, salary=4000)
    _wrestler(db, "pricey")
    with pytest.raises(league_rules.LeagueRuleError, match=r"\$14,000 a week, over the \$10,000 cap"):
        _sign(db, "pricey", salary=6000)
    _sign(db, "pricey", salary=2000)  # exactly at the cap is fine
    _wrestler(db, "fourth")
    with pytest.raises(league_rules.LeagueRuleError, match="would have 4 wrestlers, and the most is 3"):
        _sign(db, "fourth", salary=2000)
    # AI promotions aren't bound.
    _roster(db, "ai", 5, salary=9000)
    _sign(db, "fourth", fed="ai", salary=9000)


def test_renewal_raise_over_the_cap_is_refused_but_a_cut_is_fine(db):
    _set(db, salary_cap=10_000)
    _roster(db, "home", 2, salary=4000)
    renewal = ContractRenewalDB(world_id="w", contract_id="c-home0", wrestler_id="home0", federation_id="home",
                                status="open", current_salary=4000, ask_salary=9000, opened_date=TODAY,
                                deadline="2027-01-01")
    db.add(renewal)
    db.flush()
    with pytest.raises(league_rules.LeagueRuleError, match="over the"):
        renewals.promoter_offer(db, renewal, 8000, 52, TODAY, Feed().log)
    assert renewal.offer_salary is None or renewal.offer_salary != 8000
    league_rules.check(db, _w(db), "home", add_salary=-500)  # paying less never breaks the cap


def test_career_asks_respect_the_cap_and_roster_minimum(db):
    _set(db, salary_cap=8_050, roster_min=2)
    _roster(db, "home", 2, salary=4000)
    wrestler = db.get(GameWrestlerDB, "home0")
    raise_ask = create_intent(db, "w", "home0", "raise_request", TODAY, federation_id="home",
                              payload={}, enforce_caps=False)
    with pytest.raises(league_rules.LeagueRuleError, match="cap"):
        career_asks.grant(db, raise_ask, wrestler, TODAY)
    assert db.get(ContractDB, "c-home0").salary_weekly == 4000
    release = create_intent(db, "w", "home0", "release_request", TODAY, federation_id="home",
                            payload={}, enforce_caps=False)
    with pytest.raises(league_rules.LeagueRuleError, match="down to 1 wrestlers, and the fewest is 2"):
        career_asks.grant(db, release, wrestler, TODAY)


# -- trades, loans, the deadline and the host veto ------------------------------------------

def test_trades_check_both_sides_and_the_deadline(db):
    _set(db, salary_cap=12_000, roster_min=1, roster_max=3)
    _roster(db, "home", 2, salary=3000)
    _roster(db, "away", 1, salary=9000)
    with pytest.raises(league_rules.LeagueRuleError, match="HOME's payroll would be"):
        deals.propose_trade(db, _w(db), "home", "away", [], ["away0"])
    with pytest.raises(league_rules.LeagueRuleError, match="AWAY would be down to 0"):
        deals.propose_trade(db, _w(db), "away", "home", ["away0"], [])
    deal = deals.propose_trade(db, _w(db), "home", "away", ["home0"], [])
    _w(db).current_game_date = "2026-11-02"
    with pytest.raises(league_rules.LeagueRuleError, match=r"trade deadline \(Nov 1\) has passed"):
        deals.accept(db, deal, _w(db), Feed().log)
    _w(db).current_game_date = "2027-01-01"  # open again in the new year
    deals.accept(db, deal, _w(db), Feed().log)
    assert deal.status == "completed"


def test_loan_counts_where_the_wrestler_is(db):
    _set(db, roster_max=2)
    _roster(db, "home", 2)
    _roster(db, "away", 2)
    with pytest.raises(league_rules.LeagueRuleError, match="HOME would have 3"):
        deals.propose_loan(db, _w(db), "away", "home", "away0", 2)
    _set(db, roster_max=3)
    deal = deals.propose_loan(db, _w(db), "home", "away", "home0", 2)
    _set(db, roster_max=2)
    with pytest.raises(league_rules.LeagueRuleError, match="AWAY would have 3"):
        deals.accept(db, deal, _w(db), Feed().log)


def test_host_veto(db):
    _set(db, host_veto=True)
    _roster(db, "home", 5)
    _roster(db, "away", 5)
    _roster(db, "third", 5)
    feed = Feed()
    # Between two other promoters: waits for the host.
    deal = deals.propose_trade(db, _w(db), "away", "third", ["away0"], ["third0"])
    deals.accept(db, deal, _w(db), feed.log)
    assert deal.status == "awaiting_host"
    assert db.get(ContractDB, "c-away0").federation_id == "away"
    assert deals.serialize(db, deal, "away")["waiting_on_host"]
    # The wrestlers stay locked while it waits.
    with pytest.raises(ValueError):
        deals.propose_trade(db, _w(db), "away", "home", ["away0"], [])
    deals.host_decide(db, deal, _w(db), False, feed.log)
    assert deal.status == "vetoed" and db.get(ContractDB, "c-away0").federation_id == "away"

    deal = deals.propose_trade(db, _w(db), "away", "third", ["away0"], ["third0"])
    deals.accept(db, deal, _w(db), feed.log)
    deals.host_decide(db, deal, _w(db), True, feed.log)
    assert deal.status == "completed" and db.get(ContractDB, "c-away0").federation_id == "third"
    assert deal.outcome.endswith("The host approved it.")

    # The host's own deals don't wait.
    own = deals.propose_trade(db, _w(db), "home", "away", ["home0"], [])
    deals.accept(db, own, _w(db), feed.log)
    assert own.status == "completed"
    kinds = [k for k, _ in feed.public]
    assert "deal_vetoed" in kinds and "deal_approved" in kinds


def test_a_host_who_says_nothing_lets_it_through(db):
    _set(db, host_veto=True)
    _roster(db, "away", 5)
    _roster(db, "third", 5)
    deal = deals.propose_loan(db, _w(db), "away", "third", "away0", 2)
    feed = Feed()
    deals.accept(db, deal, _w(db), feed.log)
    deals.process_deals(db, _w(db), "2026-04-03", feed.log, feed.private_event)
    assert deal.status == "awaiting_host"
    deals.process_deals(db, _w(db), "2026-04-04", feed.log, feed.private_event)
    assert deal.status == "active"
    assert "No word from the host in time" in feed.private[-1][0]


def test_log_has_league_moves_only(db):
    db.add_all([
        GameNarrativeLogDB(world_id="w", game_date="2026-03-01", tick=1, event_type="signing",
                           description="Ace signed with HOME", involved_entities=["ace", "home"]),
        GameNarrativeLogDB(world_id="w", game_date="2026-03-02", tick=2, event_type="talent_signing",
                           description="An AI signing", involved_entities=["x", "ai"]),
        GameNarrativeLogDB(world_id="w", game_date="2026-03-03", tick=3, event_type="match_result",
                           description="Not a move", involved_entities=["home"]),
    ])
    db.flush()
    assert league_rules.log(db, _w(db)) == [
        {"date": "2026-03-01", "kind": "signing", "text": "Ace signed with HOME", "federation_ids": ["home"]}]


# -- routes ------------------------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "league.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        _world(db)
        _roster(db, "home", 2, salary=5000)
        _roster(db, "away", 2)
        _roster(db, "third", 2)
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("host", "away", "third")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_league_page_and_host_controls(api):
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
    with sessions() as db:
        assert db.get(PromoterDealDB, deal["id"]).status == "vetoed"
