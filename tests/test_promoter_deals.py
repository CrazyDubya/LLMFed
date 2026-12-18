"""Deals between player promoters: loans and trades, the daily tick, and the routes."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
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


def _world(db):
    db.add(WorldDB(id="w", name="Deals", current_game_date=TODAY))
    for fid, npc in (("home", False), ("away", False), ("ai", True)):
        db.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                budget=100_000))
    db.flush()
    for user, fid in (("u-home", "home"), ("u-away", "away")):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        db.flush()
        db.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    db.flush()


def _wrestler(db, wid, fed, *, salary=3000, ends="2027-01-01"):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title()))
    db.flush()
    contract = ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                          salary_weekly=salary, start_date="2026-01-01", end_date=ends)
    db.add(contract)
    db.flush()
    return contract


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    _world(session)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _w(db):
    return db.get(WorldDB, "w")


def _active(db, wid):
    return db.query(ContractDB).filter_by(wrestler_id=wid, status="active").all()


def _day(db, date):
    world = _w(db)
    world.current_game_date = date
    feed = Feed()
    deals.process_deals(db, world, date, feed.log, feed.private_event)
    db.flush()
    return feed


# ---------------------------------------------------------------------------
# Who can deal
# ---------------------------------------------------------------------------

def test_only_player_promotions_can_deal(db):
    _wrestler(db, "ace", "home")
    with pytest.raises(ValueError, match="another promotion run by a player"):
        deals.propose_loan(db, _w(db), "home", "ai", "ace", 4)
    with pytest.raises(ValueError, match="run by a player"):
        deals.propose_loan(db, _w(db), "ai", "home", "ace", 4)
    with pytest.raises(ValueError, match="another promotion"):
        deals.propose_loan(db, _w(db), "home", "home", "ace", 4)
    assert [f.id for f in deals.partners(db, "w", "home")] == ["away"]


@pytest.mark.parametrize("weeks", [0, 9])
def test_a_loan_runs_one_to_eight_weeks(db, weeks):
    _wrestler(db, "ace", "home")
    with pytest.raises(ValueError, match="1 to 8 weeks"):
        deals.propose_loan(db, _w(db), "home", "away", "ace", weeks)


def test_champions_cannot_be_loaned_or_traded(db):
    _wrestler(db, "champ", "home")
    db.add(ChampionshipDB(id="belt", world_id="w", federation_id="home", name="Belt", current_holder_id="champ"))
    db.flush()
    with pytest.raises(ValueError, match="holds a title"):
        deals.propose_loan(db, _w(db), "home", "away", "champ", 2)
    with pytest.raises(ValueError, match="holds a title"):
        deals.propose_trade(db, _w(db), "home", "away", ["champ"], [])
    assert deals.dealable(db, _w(db), "home") == []


def test_wrestlers_in_talks_booked_or_played_are_held_back(db):
    for wid in ("talks", "booked", "played", "free"):
        _wrestler(db, wid, "home")
    db.add(ContractRenewalDB(world_id="w", contract_id="c-talks", wrestler_id="talks", federation_id="home",
                             current_salary=3000, ask_salary=3000, deadline="2027-01-01", opened_date=TODAY))
    db.add(ShowDB(id="next", world_id="w", federation_id="home", name="Next", game_date="2026-04-05"))
    db.add(MatchDB(id="m", world_id="w"))
    db.flush()
    db.add(ShowSegmentDB(show_id="next", position=1, segment_type="match", match_id="m"))
    db.add(MatchParticipantDB(match_id="m", wrestler_id="booked"))
    db.add(UserDB(id="u-pl", username="pl", email="pl@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="u-pl", world_id="w", player_type="wrestler", wrestler_id="played"))
    db.flush()
    assert [r["wrestler_id"] for r in deals.dealable(db, _w(db), "home")] == ["free"]
    with pytest.raises(ValueError, match="contract talks"):
        deals.propose_loan(db, _w(db), "home", "away", "talks", 2)
    with pytest.raises(ValueError, match="booked"):
        deals.propose_loan(db, _w(db), "home", "away", "booked", 2)
    with pytest.raises(ValueError, match="played by someone"):
        deals.propose_loan(db, _w(db), "home", "away", "played", 2)


def test_a_wrestler_can_only_be_in_one_open_deal(db):
    _wrestler(db, "ace", "home")
    deals.propose_loan(db, _w(db), "home", "away", "ace", 2)
    with pytest.raises(ValueError, match="already in a deal"):
        deals.propose_trade(db, _w(db), "home", "away", ["ace"], [])


def test_a_loan_cannot_outlast_the_contract(db):
    _wrestler(db, "ace", "home", ends="2026-04-20")
    with pytest.raises(ValueError, match="before a 4-week loan"):
        deals.propose_loan(db, _w(db), "home", "away", "ace", 4)
    assert deals.propose_loan(db, _w(db), "home", "away", "ace", 2).terms["weeks"] == 2


# ---------------------------------------------------------------------------
# Loans
# ---------------------------------------------------------------------------

def test_asking_to_borrow_makes_the_owner_the_lender(db):
    _wrestler(db, "ace", "away", salary=4000)
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 3, fee=5000)
    assert deal.terms["lender_federation_id"] == "away"
    assert deal.terms["borrower_federation_id"] == "home"
    assert deal.terms["salary_weekly"] == 4000
    assert deal.respond_by == "2026-04-08"


def test_an_accepted_loan_moves_the_wrestler_and_the_fee(db):
    _wrestler(db, "ace", "home", salary=4000)
    deal = deals.propose_loan(db, _w(db), "away", "home", "ace", 3, fee=5000)  # away asks to borrow
    feed = Feed()
    deals.accept(db, deal, _w(db), feed.log)
    stand_in, = _active(db, "ace")
    assert stand_in.federation_id == "away" and stand_in.salary_weekly == 4000
    assert stand_in.loan_deal_id == deal.id and stand_in.end_date == "2026-04-22"
    assert db.get(ContractDB, "c-ace").status == "loaned"
    assert db.get(GameFederationDB, "away").budget == 95_000
    assert db.get(GameFederationDB, "home").budget == 105_000
    assert deal.status == "active" and deal.ends_on == "2026-04-22"
    assert feed.public == [("wrestler_loaned", "Ace joins AWAY on loan from HOME for 3 weeks.")]


def test_the_borrower_must_afford_the_fee(db):
    _wrestler(db, "ace", "home")
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 3, fee=500_000)
    with pytest.raises(ValueError, match="can't cover"):
        deals.accept(db, deal, _w(db), Feed().log)
    assert deal.status == "proposed"


def test_a_loan_ends_and_the_wrestler_goes_home(db):
    _wrestler(db, "ace", "home")
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 1)
    deals.accept(db, deal, _w(db), Feed().log)
    db.add(ChampionshipDB(id="away-belt", world_id="w", federation_id="away", name="Belt", current_holder_id="ace"))
    db.flush()
    assert _day(db, "2026-04-07").private == []
    feed = _day(db, "2026-04-08")
    home, = _active(db, "ace")
    assert home.id == "c-ace" and home.federation_id == "home"
    assert db.get(ContractDB, deal.terms["loan_contract_id"]).status == "loan_ended"
    assert db.get(ChampionshipDB, "away-belt").current_holder_id is None
    assert deal.status == "completed"
    assert "back on HOME's roster" in feed.private[0][0]


def test_a_wrestler_who_retires_on_loan_does_not_come_back(db):
    _wrestler(db, "ace", "home")
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 1)
    deals.accept(db, deal, _w(db), Feed().log)
    stand_in = db.get(ContractDB, deal.terms["loan_contract_id"])
    stand_in.status = "terminated"
    db.get(GameWrestlerDB, "ace").is_active = False
    _day(db, "2026-04-08")
    assert db.get(ContractDB, "c-ace").status == "terminated"
    assert _active(db, "ace") == []


def test_unanswered_offers_lapse_after_a_week(db):
    _wrestler(db, "ace", "home")
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 2)
    _day(db, "2026-04-07")
    assert deal.status == "proposed"
    feed = _day(db, "2026-04-08")
    assert deal.status == "expired"
    assert feed.private[0][1] == {"federation_ids": ["home"]}


def test_decline_and_withdraw_only_while_proposed(db):
    _wrestler(db, "ace", "home")
    _wrestler(db, "bo", "home")
    first = deals.propose_loan(db, _w(db), "home", "away", "ace", 2)
    second = deals.propose_loan(db, _w(db), "home", "away", "bo", 2)
    deals.decline(db, first, TODAY)
    deals.withdraw(db, second, TODAY)
    assert (first.status, second.status) == ("declined", "withdrawn")
    with pytest.raises(ValueError):
        deals.accept(db, first, _w(db), Feed().log)
    assert deals.propose_loan(db, _w(db), "home", "away", "ace", 2).status == "proposed"


def test_loans_stay_out_of_renewals_and_the_talent_market(db):
    _wrestler(db, "ace", "home", ends="2026-04-25")
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 2)
    deals.accept(db, deal, _w(db), Feed().log)
    stand_in = db.get(ContractDB, deal.terms["loan_contract_id"])
    renewals.process_renewals(db, _w(db), TODAY, Feed().log, Feed().private_event)
    assert db.query(ContractRenewalDB).count() == 0
    with pytest.raises(ValueError, match="on loan"):
        renewals.open_early(db, stand_in, db.get(GameWrestlerDB, "ace"), TODAY)
    assert market._market_contracts(db, _w(db), "ai").count() == 0


def test_the_ticker_does_not_call_a_loan_ending_a_free_agency(db):
    from game_service.world_ticker import WorldTicker
    _wrestler(db, "ace", "home")
    deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 1)
    deals.accept(db, deal, _w(db), Feed().log)
    db.commit()
    ticker = WorldTicker(db, "w")
    ticker._check_contracts("2026-04-09")
    assert db.get(ContractDB, deal.terms["loan_contract_id"]).status == "active"


# ---------------------------------------------------------------------------
# Trades
# ---------------------------------------------------------------------------

def test_a_trade_swaps_contracts_unchanged_with_cash(db):
    _wrestler(db, "ace", "home", salary=5000)
    _wrestler(db, "bo", "away", salary=2000, ends="2026-09-01")
    deal = deals.propose_trade(db, _w(db), "home", "away", ["ace"], ["bo"], cash=-10_000)
    assert deal.terms["salaries"] == {"ace": 5000, "bo": 2000}
    feed = Feed()
    deals.accept(db, deal, _w(db), feed.log)
    ace, bo = db.get(ContractDB, "c-ace"), db.get(ContractDB, "c-bo")
    assert (ace.federation_id, ace.salary_weekly, ace.end_date) == ("away", 5000, "2027-01-01")
    assert (bo.federation_id, bo.salary_weekly, bo.end_date) == ("home", 2000, "2026-09-01")
    assert db.get(GameFederationDB, "away").budget == 90_000  # negative cash: the partner pays
    assert db.get(GameFederationDB, "home").budget == 110_000
    assert deal.status == "completed"
    assert feed.public[0][0] == "wrestlers_traded"


def test_a_trade_is_checked_again_when_accepted(db):
    _wrestler(db, "ace", "home")
    deal = deals.propose_trade(db, _w(db), "home", "away", ["ace"], [])
    db.get(ContractDB, "c-ace").salary_weekly = 9000
    with pytest.raises(ValueError, match="salary"):
        deals.accept(db, deal, _w(db), Feed().log)
    db.get(ContractDB, "c-ace").federation_id = "ai"
    with pytest.raises(ValueError, match="signed to HOME"):
        deals.accept(db, deal, _w(db), Feed().log)


def test_trade_limits(db):
    for n in range(5):
        _wrestler(db, f"h{n}", "home")
    with pytest.raises(ValueError, match="at least one"):
        deals.propose_trade(db, _w(db), "home", "away", [], [])
    with pytest.raises(ValueError, match="at most 3"):
        deals.propose_trade(db, _w(db), "home", "away", ["h0", "h1", "h2", "h3"], [])
    with pytest.raises(ValueError, match="signed to AWAY"):
        deals.propose_trade(db, _w(db), "home", "away", [], ["h0"])


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "deals.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        _world(db)
        _wrestler(db, "ace", "home", salary=4000)
        _wrestler(db, "bo", "away", salary=2000)
        db.add(UserDB(id="u-out", username="out", email="out@example.test", password_hash="x"))
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"}
              for n in ("home", "away", "out")}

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


def test_both_promoters_must_say_yes(api):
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
    with sessions() as db:
        assert db.get(ContractDB, "c-ace").federation_id == "away"
        assert db.query(GameNarrativeLogDB).filter_by(event_type="wrestlers_traded").count() == 1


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


def test_withdraw_is_for_the_proposer(api):
    client, tokens, sessions = api
    deal = client.post("/game/federations/home/deals", headers=tokens["home"], json={
        "kind": "loan", "partner_federation_id": "away", "loan": {"wrestler_id": "ace", "weeks": 2}}).json()
    assert client.post(f"/game/deals/{deal['id']}/withdraw", headers=tokens["away"]).status_code == 403
    resp = client.post(f"/game/deals/{deal['id']}/decline", headers=tokens["away"])
    assert resp.json()["status"] == "declined"
    with sessions() as db:
        assert db.query(PromoterDealDB).one().status == "declined"


# ---------------------------------------------------------------------------
# Joint supershows
# ---------------------------------------------------------------------------

def _show(db, sid="big", fed="home", date="2026-04-10"):
    db.add(ShowDB(id=sid, world_id="w", federation_id=fed, name=sid.title(), game_date=date))
    db.flush()
    return db.get(ShowDB, sid)


def _supershow(db, **terms):
    _show(db)
    deal = deals.propose_supershow(db, _w(db), "home", "away", "big", **terms)
    deals.accept(db, deal, _w(db), Feed().log)
    db.flush()
    return deal


def test_a_supershow_is_on_one_of_the_hosts_upcoming_shows(db):
    _show(db, "theirs", fed="away")
    _show(db, "today", date=TODAY)
    _show(db)
    with pytest.raises(ValueError, match="HOME's upcoming shows"):
        deals.propose_supershow(db, _w(db), "home", "away", "theirs")
    with pytest.raises(ValueError, match="at least a day away"):
        deals.propose_supershow(db, _w(db), "home", "away", "today")
    with pytest.raises(ValueError, match="10 to 90"):
        deals.propose_supershow(db, _w(db), "home", "away", "big", guest_share=95)
    with pytest.raises(ValueError, match="2 to 6"):
        deals.propose_supershow(db, _w(db), "home", "away", "big", segments_each=1)
    with pytest.raises(ValueError, match="run by a player"):
        deals.propose_supershow(db, _w(db), "home", "ai", "big")
    deal = deals.propose_supershow(db, _w(db), "home", "away", "big")
    assert deal.terms["guest_share"] == 50 and deal.terms["segments_each"] == 4
    assert deal.respond_by == "2026-04-08"
    with pytest.raises(ValueError, match="already in a supershow"):
        deals.propose_supershow(db, _w(db), "home", "away", "big")
    assert [s["show_id"] for s in deals.overview(db, _w(db), "home")["shows"]] == []


def test_an_offer_lapses_before_the_show_date(db):
    _show(db, date="2026-04-04")
    deal = deals.propose_supershow(db, _w(db), "home", "away", "big")
    assert deal.respond_by == "2026-04-04"
    _day(db, "2026-04-04")
    assert deal.status == "expired"


def test_accepting_announces_the_joint_show(db):
    _show(db)
    deal = deals.propose_supershow(db, _w(db), "home", "away", "big", guest_share=40, segments_each=3)
    feed = Feed()
    deals.accept(db, deal, _w(db), feed.log)
    assert deal.status == "active" and deal.ends_on == "2026-04-10"
    assert deals.joint_deal(db, "big") is deal
    assert feed.public[0][0] == "joint_supershow"


def test_the_gate_splits_once_the_show_has_run(db):
    deal = _supershow(db, guest_share=40)
    home, away = db.get(GameFederationDB, "home"), db.get(GameFederationDB, "away")
    home.weekly_revenue, away.weekly_revenue = 0, 0
    _day(db, "2026-04-09")
    assert deal.status == "active"
    show = db.get(ShowDB, "big")
    show.is_completed, show.gate_revenue = True, 50_000
    home.weekly_revenue = 50_000
    feed = _day(db, "2026-04-10")
    assert deal.status == "completed"
    assert (home.weekly_revenue, away.weekly_revenue) == (30_000, 20_000)
    assert deal.terms["gate"] == 50_000 and deal.terms["guest_cut"] == 20_000
    assert "share is $20,000" in feed.private[0][0]


def test_a_show_that_never_runs_splits_nothing(db):
    deal = _supershow(db)
    db.get(ShowDB, "big").is_canceled = True
    _day(db, "2026-04-10")
    assert deal.status == "void"
    assert db.get(GameFederationDB, "away").weekly_revenue in (0, None)


def test_each_side_has_its_own_half_of_the_card(db):
    _supershow(db, segments_each=2)
    show = db.get(ShowDB, "big")
    for n, side in enumerate(("home", None, "away")):
        db.add(ShowSegmentDB(show_id="big", position=n + 1, segment_type="promo", booked_by_federation_id=side))
    db.flush()
    assert deals.segments_booked(db, show, "home") == 2
    assert deals.segments_booked(db, show, "away") == 1
    with pytest.raises(ValueError, match="half of this joint card is full"):
        deals.booking_room(db, show, "home")
    deals.booking_room(db, show, "away")


def test_joint_supershow_promo_turns_require_the_booking_promoters_npc_roster(api):
    client, tokens, sessions = api
    with sessions.begin() as db:
        _supershow(db)
        for wid in ("ace", "bo"):
            db.get(GameWrestlerDB, wid).alignment = "face"
        _wrestler(db, "player", "away")
        player = db.get(GameWrestlerDB, "player")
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
    with sessions.begin() as db:
        simulate_show(db, db.get(ShowDB, "big"), _w(db), Feed().log)
        assert db.get(GameWrestlerDB, "bo").alignment == "heel"
        assert db.get(GameWrestlerDB, "ace").alignment == "face"


def test_a_joint_supershow_is_booked_by_both_promoters(api):
    client, tokens, sessions = api
    with sessions.begin() as db:
        _show(db)
        _wrestler(db, "cy", "away")
        _wrestler(db, "dee", "home")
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


def test_promoter_cannot_book_rival_federation_wrestlers(api):
    client, tokens, sessions = api
    with sessions.begin() as db:
        _show(db, "away1", fed="away")
        _show(db, "away2", fed="away", date="2026-04-12")
        _wrestler(db, "cy", "away")

    match_resp = client.post("/game/shows/away1/matches", headers=tokens["away"], json={
        "participant_ids": ["bo", "ace"],
        "match_type": "singles",
        "planned_winner_id": "bo",
    })
    assert match_resp.status_code == 400, match_resp.text
    assert "active contract" in match_resp.json()["message"]

    promo_speaker = client.post("/game/shows/away1/promos", headers=tokens["away"], params={"wrestler_id": "ace"})
    assert promo_speaker.status_code == 400, promo_speaker.text
    assert "active contract" in promo_speaker.json()["message"]

    promo_target = client.post(
        "/game/shows/away1/promos", headers=tokens["away"],
        params={"wrestler_id": "bo", "target_wrestler_id": "ace"},
    )
    assert promo_target.status_code == 400, promo_target.text
    assert "active contract" in promo_target.json()["message"]

    draft_match = client.post("/game/shows/away2/card-draft/book", headers=tokens["away"], json={
        "segments": [
            {"kind": "match", "participant_ids": ["bo", "ace"], "match_type": "singles"},
            {"kind": "promo", "wrestler_id": "ace"},
        ],
    })
    assert draft_match.status_code == 409, draft_match.text
    assert "active contract" in draft_match.json()["message"]

    draft_promo = client.post("/game/shows/away2/card-draft/book", headers=tokens["away"], json={
        "segments": [
            {"kind": "match", "participant_ids": ["bo", "cy"], "match_type": "singles"},
            {"kind": "promo", "wrestler_id": "ace"},
        ],
    })
    assert draft_promo.status_code == 409, draft_promo.text
    assert "active contract" in draft_promo.json()["message"]
    with sessions() as db:
        assert db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id.in_(["away1", "away2"])).count() == 0

    own_match = client.post("/game/shows/away1/matches", headers=tokens["away"], json={
        "participant_ids": ["bo", "cy"], "match_type": "singles",
    })
    assert own_match.status_code == 201, own_match.text
    own_promo = client.post("/game/shows/away1/promos", headers=tokens["away"], params={"wrestler_id": "bo"})
    assert own_promo.status_code == 201, own_promo.text
    own_draft = client.post("/game/shows/away2/card-draft/book", headers=tokens["away"], json={
        "segments": [
            {"kind": "match", "participant_ids": ["bo", "cy"], "match_type": "singles"},
            {"kind": "promo", "wrestler_id": "bo"},
        ],
    })
    assert own_draft.status_code == 200, own_draft.text
    assert len(own_draft.json()["segments"]) == 2


def test_loaned_wrestler_can_be_booked_by_borrower_only(api):
    client, tokens, sessions = api
    with sessions.begin() as db:
        _show(db, "home-show", fed="home")
        _show(db, "away-show", fed="away")
        _wrestler(db, "dee", "home")
        deal = deals.propose_loan(db, _w(db), "home", "away", "ace", 2)
        deals.accept(db, deal, _w(db), Feed().log)

    assert client.post("/game/shows/away-show/matches", headers=tokens["away"], json={
        "participant_ids": ["bo", "ace"], "match_type": "singles",
    }).status_code == 201
    assert client.post(
        "/game/shows/away-show/promos", headers=tokens["away"], params={"wrestler_id": "ace"},
    ).status_code == 201

    assert client.post("/game/shows/home-show/matches", headers=tokens["home"], json={
        "participant_ids": ["ace", "dee"], "match_type": "singles",
    }).status_code == 400
    assert client.post(
        "/game/shows/home-show/promos", headers=tokens["home"], params={"wrestler_id": "ace"},
    ).status_code == 400


def test_joint_supershow_enforces_each_promoters_own_roster(api):
    client, tokens, sessions = api
    with sessions.begin() as db:
        _supershow(db, segments_each=3)
        _wrestler(db, "cy", "away")
        _wrestler(db, "dee", "home")

    assert client.post("/game/shows/big/matches", headers=tokens["away"], json={
        "participant_ids": ["bo", "ace"], "match_type": "singles",
    }).status_code == 400
    assert client.post(
        "/game/shows/big/promos", headers=tokens["away"], params={"wrestler_id": "ace"},
    ).status_code == 400
    assert client.post("/game/shows/big/matches", headers=tokens["home"], json={
        "participant_ids": ["ace", "bo"], "match_type": "singles",
    }).status_code == 400
    assert client.post(
        "/game/shows/big/promos", headers=tokens["home"], params={"wrestler_id": "bo"},
    ).status_code == 400

    assert client.post("/game/shows/big/matches", headers=tokens["away"], json={
        "participant_ids": ["bo", "cy"], "match_type": "singles",
    }).status_code == 201
    assert client.post("/game/shows/big/matches", headers=tokens["home"], json={
        "participant_ids": ["ace", "dee"], "match_type": "singles",
    }).status_code == 201

