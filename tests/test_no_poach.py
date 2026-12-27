"""No-poach pacts: two promotions agree not to sign each other's people, with a price for breaking it."""

import pytest

from game_service import inter_federation_service as market
from game_service import pact_service as pacts
from models.game_models import (
    ContractDB, GameFederationDB, PromotionPactDB, RivalPromoterDB, RivalStandingDB, TalentOfferDB,
)

URL = "/federations/raw/pacts"


@pytest.fixture
def two(small_api):
    small = small_api.small
    small.fed("raw", is_npc=False, prestige=50)
    small.fed("ecw", prestige=50)
    small_api.player("me", fed="raw")
    small.add(RivalPromoterDB(world_id="w", federation_id="ecw", name="Rex Gold", style="old_school", catchphrase="x",
                              respects="x", despises="x"))
    small.wrestler("ace", "raw", popularity=80)
    small.wrestler("bo", "ecw", popularity=70)
    small.db.commit()
    return small


def _pact(api, small, price=50_000):
    view = api.as_user("me").post(URL, {"pact_kind": "no_poach", "partner_federation_id": "ecw", "price": price}, 201)
    assert view["pacts"][0]["status"] == "active" and view["pacts"][0]["price"] == price
    small.db.expire_all()
    return small.db.query(PromotionPactDB).one()


def test_ai_offers_stop_and_the_ones_already_out_are_taken_back(small_api, two, monkeypatch):
    two.add(TalentOfferDB(id="o", world_id="w", federation_id="ecw", wrestler_id="ace", salary_offered=1,
                          offered_date="2026-03-01", expires_date="2026-03-15"))
    two.db.commit()
    _pact(small_api, two)
    assert two.db.get(TalentOfferDB, "o").status == "rejected"
    monkeypatch.setattr(market.random, "random", lambda: 0.0)
    market.generate_talent_offers(two.db, two.world, [], two.log, "2026-03-02")
    two.db.flush()
    assert two.db.query(TalentOfferDB).filter_by(status="pending").count() == 0
    two.db.query(PromotionPactDB).one().status = "settled"
    two.db.flush()
    market.generate_talent_offers(two.db, two.world, [], two.log, "2026-03-02")
    two.db.flush()
    assert two.db.query(TalentOfferDB).filter_by(status="pending").one().wrestler_id == "ace"


def test_signing_their_wrestler_costs_the_price_and_their_trust(small_api, two):
    pact = _pact(small_api, two)
    offers = "/worlds/w/federations/raw/talent-offers"
    (target,) = small_api.get(offers)["targets"]
    assert target["pact_price"] == 50_000
    small_api.post(offers, {"wrestler_id": "bo", "kind": "buyout", "salary_offered": 2000}, 201)
    market.process_promoter_offers(two.db, two.world, [], two.log, "2026-03-03", lambda *a: None)
    assert two.db.query(ContractDB).filter_by(wrestler_id="bo", federation_id="raw", status="active").count() == 1
    fee = target["buyout_fee"]
    assert pact.status == "broken" and "RAW signed Bo and paid ECW $50,000" in pact.outcome
    assert two.db.get(GameFederationDB, "raw").budget == 500_000 - fee - 50_000
    standing = two.db.query(RivalStandingDB).filter_by(rival_federation_id="ecw").one()
    assert standing.regard == pacts.BROKEN_REGARD and "giving their word" in standing.grudges[-1]["reason"]


def test_kept_to_the_end_it_builds_trust(small_api, two):
    pact = _pact(small_api, two)
    two.world.current_game_date = pact.ends_on
    pacts.tick(two.db, two.world, pact.ends_on, two.log, two.tell)
    assert pact.status == "settled" and "kept their word" in two.private[-1][0]
    assert two.db.query(RivalStandingDB).filter_by(rival_federation_id="ecw").one().regard == pacts.KEPT_REGARD
    assert pacts.no_poach(two.db, "w", "raw") == {}


@pytest.mark.parametrize("style,regard,price,yes", [
    ("shark", 0, 100_000, True), ("shark", 90, 99_000, False), ("old_school", -20, 10_000, True),
    ("old_school", -21, 10_000, False), ("showman", 0, 10_000, True), ("upstart", 0, 10_000, True)])
def test_ai_promoters_decide_by_style(two, style, regard, price, yes):
    pact = PromotionPactDB(terms={"price": price})
    feds = [two.db.get(GameFederationDB, f) for f in ("raw", "ecw")]
    assert pacts._peace_ai(two.db, two.world, pact, *feds, style, regard)[0] is yes


def test_the_price_has_limits(small_api, two):
    small_api.as_user("me").post(URL, {"pact_kind": "no_poach", "partner_federation_id": "ecw", "price": 5}, 422)
