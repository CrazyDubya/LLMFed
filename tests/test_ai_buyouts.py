"""An AI promotion that signs someone mid-deal pays for them, and the belt stays behind."""

import pytest

from game_service import inter_federation_service as market
from models.game_models import ContractDB, TalentOfferDB

TODAY = "2026-03-08"


@pytest.fixture
def raid(small, monkeypatch):
    monkeypatch.setattr(market.random, "random", lambda: 0.0)  # always says yes
    small.fed("mine", is_npc=False, budget=10_000)
    small.fed("rival", budget=50_000)
    small.wrestler("ace", fed="mine", salary=2_000)
    small.add(TalentOfferDB(id="o", world_id="w", federation_id="rival", wrestler_id="ace", salary_offered=4_000,
                            contract_length_weeks=52, offered_date="2026-03-01", expires_date="2026-03-15"))
    left = []

    def run():
        market.process_talent_offers(small.db, small.world, small.lines, small.log, TODAY,
                                     lambda wid, fid, day: left.append((wid, fid, day)))
        small.db.flush()
        return small.db.get(TalentOfferDB, "o"), left
    return small, run


def test_the_buyer_pays_four_weeks_and_the_new_deal_ends(raid):
    small, run = raid
    offer, left = run()

    assert offer.status == "accepted" and offer.buyout_fee == 8_000
    feds = {f.id: f.budget for f in small.db.query(market.GameFederationDB)}
    assert feds == {"mine": 18_000, "rival": 42_000}
    new = small.db.query(ContractDB).filter_by(wrestler_id="ace", status="active").one()
    assert (new.federation_id, new.end_date) == ("rival", "2027-03-07")
    assert left == [("ace", "mine", TODAY)]
    assert any("pays MINE $8,000 to buy out Ace" in text for _, text in small.logged)


def test_a_champion_leaves_the_belt_behind(raid):
    small, run = raid
    belt = small.title("world title", "mine", holder="ace")
    run()

    assert belt.current_holder_id is None
    assert "TITLE VACATED: World Title" in small.lines


def test_a_promotion_that_cannot_pay_gets_nobody(raid):
    small, run = raid
    small.db.get(market.GameFederationDB, "rival").budget = 7_999
    offer, _ = run()

    assert offer.status == "rejected" and "couldn't pay" in offer.outcome
    assert small.db.query(ContractDB).filter_by(wrestler_id="ace", status="active").one().federation_id == "mine"


def test_a_free_agent_costs_no_buyout(raid):
    small, run = raid
    small.db.get(ContractDB, "c-ace").status = "expired"
    small.db.flush()
    offer, _ = run()

    assert offer.status == "accepted" and offer.buyout_fee is None
    assert small.db.get(market.GameFederationDB, "rival").budget == 50_000
