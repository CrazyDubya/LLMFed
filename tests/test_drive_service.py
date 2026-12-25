"""What drives a wrestler: the ask, the clauses, settling, rival offers and what they ask for."""

import pytest

from game_service import career_asks, contract_renewal_service as renewals, drive_service, persona_service
from game_service.multiplayer_service import rank_offers
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, TalentOfferDB
from models.wrestler_models import WrestlerBackstoryDB
from tests.test_contract_renewals import TODAY, Feed, _promoter_world, _row, _run, _world, _wrestler
from tests.test_contract_renewals import db  # noqa: F401  (pytest fixture)


def _driven(db, wid, motivation, **kw):  # noqa: F811
    contract = _wrestler(db, wid, **kw)
    db.add(WrestlerBackstoryDB(wrestler_id=wid, wrestling_motivation=motivation))
    db.flush()
    return contract


def _ask(db, wid):  # noqa: F811
    """What they ask for when they're paid what they're worth today."""
    contract, wrestler = db.get(ContractDB, f"c-{wid}"), db.get(GameWrestlerDB, wid)
    contract.salary_weekly = renewals.market_salary(db, wrestler)
    return renewals.wrestler_ask(db, contract, wrestler, TODAY)


def test_every_stored_motivation_has_a_drive():
    assert set(drive_service.DRIVES) == set(persona_service.MOTIVATIONS)


def test_money_asks_for_more_and_family_for_less(db):  # noqa: F811
    _world(db)
    for wid, motivation in (("cash", "money"), ("kin", "family_tradition"), ("art", "artistic_expression")):
        _driven(db, wid, motivation)
    _wrestler(db, "plain")
    assert _ask(db, "cash") > _ask(db, "plain") > _ask(db, "kin")
    assert _ask(db, "art") == _ask(db, "plain")


def test_fame_takes_less_to_stay_somewhere_famous(db):  # noqa: F811
    _world(db)
    _driven(db, "star", "fame")
    asks = []
    for prestige in (20, 50, 90):
        db.get(GameFederationDB, "home").prestige = prestige
        asks.append(_ask(db, "star"))
    assert asks[0] > asks[1] > asks[2]


@pytest.mark.parametrize("motivation,signs", [("artistic_expression", True), ("money", False), (None, False)])
def test_a_clause_is_worth_what_it_means_to_them(db, motivation, signs):  # noqa: F811
    _promoter_world(db)
    if motivation:
        _driven(db, "star", motivation, popularity=70)
    else:
        _wrestler(db, "star", popularity=70)
    _run(db)
    row = _row(db, "star")
    renewals.promoter_offer(db, row, row.ask_salary * 0.86, None, TODAY, Feed().log, clauses=["creative_control"])
    assert (row.status == "signed") is signs


def test_passion_settles_a_little_under_the_ask(db):  # noqa: F811
    _promoter_world(db)
    _driven(db, "star", "passion", popularity=70)
    _run(db)
    row = _row(db, "star")
    assert renewals.serialize(db, row)["drive"]["label"] == "Love of wrestling"
    renewals.promoter_offer(db, row, row.ask_salary * 0.94, None, TODAY, Feed().log)
    assert row.status == "signed"


def test_a_famous_promotion_can_beat_a_little_more_money(db):  # noqa: F811
    _world(db)
    db.add(GameFederationDB(id="big", world_id="w", name="Big", is_npc=True, prestige=95))
    db.add(GameFederationDB(id="small", world_id="w", name="Small", is_npc=True, prestige=30))
    db.flush()
    _driven(db, "star", "fame")
    _driven(db, "cash", "money")
    offers = []
    for wid in ("star", "cash"):
        for fed, pay in (("big", 5000.0), ("small", 5500.0)):
            offers.append(TalentOfferDB(world_id="w", wrestler_id=wid, federation_id=fed, salary_offered=pay,
                                        status="pending", offered_date=TODAY))
    db.add_all(offers)
    db.flush()
    ranked = rank_offers(db, "w", offers)
    assert [o.federation_id for o in ranked] == ["big", "small", "small", "big"]


def test_competitors_complain_sooner_about_not_being_booked(db):  # noqa: F811
    _world(db)
    for wid, motivation in (("racer", "competition"), ("calm", "legacy")):
        contract = _driven(db, wid, motivation, salary=30000, ends="2027-05-01")
        w = db.get(GameWrestlerDB, wid)
        w.last_booked_date, w.condition = "2026-03-16", 100  # 16 days ago
        db.flush()
        wanted = career_asks.want(db, w, contract, TODAY)
        assert (wanted and wanted[0]) == ("booking_complaint" if wid == "racer" else None)


def test_money_notices_being_underpaid_sooner(db):  # noqa: F811
    _world(db)
    for wid, motivation, asks in (("cash", "money", True), ("calm", "legacy", False)):
        contract = _driven(db, wid, motivation, ends="2027-05-01")
        w = db.get(GameWrestlerDB, wid)
        w.last_booked_date, w.condition = TODAY, 100
        contract.salary_weekly = renewals.market_salary(db, w) * 0.86
        db.flush()
        wanted = career_asks.want(db, w, contract, TODAY)
        assert (wanted is not None and wanted[0] == "raise_request") is asks
