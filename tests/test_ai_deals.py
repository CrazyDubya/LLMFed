"""Deals with AI promotions: they answer in character, bargain, and come calling."""

import pytest

from game_service import ai_deal_service as ai
from game_service import promoter_deal_service as deals
from models.game_models import (
    ContractDB, GameFederationDB, PlayerDB, PromoterDealDB, RivalPromoterDB, RivalStandingDB, ShowSegmentDB, UserDB,
)


@pytest.fixture
def two(small):
    """A player's promotion and an AI one, twelve wrestlers each, the AI run by an old-school promoter."""
    small.fed("mine", is_npc=False, budget=2_000_000)
    small.fed("them", budget=2_000_000)
    small.add(UserDB(id="u", username="u", email="u@example.test", password_hash="x"))
    small.add(PlayerDB(user_id="u", world_id="w", player_type="promoter", federation_id="mine"))
    small.add(RivalPromoterDB(world_id="w", federation_id="them", name="Hank Pike", style="old_school",
                              catchphrase="", respects="", despises=""))
    small.add(RivalStandingDB(world_id="w", rival_federation_id="them", player_federation_id="mine", regard=0,
                              grudges=[]))
    for side in ("mine", "them"):
        for n in range(12):
            small.wrestler(f"{side}{n}", side, salary=8000, ends="2028-01-01", popularity=80 - 5 * n, age=28)
    return small


def _regard(two, value):
    two.db.query(RivalStandingDB).one().regard = value
    two.db.flush()


def _style(two, style):
    two.db.query(RivalPromoterDB).one().style = style
    two.db.flush()


def _trade(two, give, get, cash=0):
    deal = deals.propose_trade(two.db, two.world, "mine", "them", give, get, cash)
    return ai.answer(two.db, two.world, deal, two.log)


def _home(two, wid):
    return two.db.query(ContractDB).filter_by(wrestler_id=wid, status="active").one().federation_id


def test_a_generous_trade_is_taken_at_once_and_remembered(two):
    deal = _trade(two, ["mine3"], ["them8"])
    assert deal.status == "completed" and "my word" in deal.outcome
    assert _home(two, "mine3") == "them" and _home(two, "them8") == "mine"
    assert two.db.query(RivalStandingDB).one().regard == ai.DONE_DEAL_REGARD


def test_a_little_short_brings_a_counter_you_can_accept(two):
    theirs = _trade(two, ["mine6"], ["them5"])
    assert theirs.proposer_federation_id == "them" and theirs.status == "proposed"
    assert theirs.terms["cash"] < 0  # they propose, so cash coming to them is negative
    assert theirs.terms["said"]
    first = two.db.query(PromoterDealDB).filter_by(proposer_federation_id="mine").one()
    assert first.status == "declined"
    budget = two.db.get(GameFederationDB, "mine").budget
    deals.accept(two.db, theirs, two.world, two.log)
    assert _home(two, "them5") == "mine" and _home(two, "mine6") == "them"
    assert two.db.get(GameFederationDB, "mine").budget == budget + theirs.terms["cash"]


def test_asking_for_a_star_for_nothing_is_just_no(two):
    deal = _trade(two, ["mine11"], ["them0"])
    assert deal.status == "declined" and deal.outcome == ai.LINES["no"]["old_school"]
    assert _home(two, "them0") == "them"


def test_a_shark_wants_more_than_old_school_and_friends_pay_less(two):
    asked = {}
    for style, regard in (("old_school", 0), ("shark", 0), ("shark", 60)):
        _style(two, style)
        _regard(two, regard)
        with two.db.begin_nested() as undo:
            asked[style, regard] = -_trade(two, ["mine6"], ["them5"]).terms["cash"]
            undo.rollback()
    assert asked["old_school", 0] < asked["shark", 60] < asked["shark", 0]


def test_a_promoter_who_cant_stand_you_wont_deal(two):
    _regard(two, -60)
    deal = _trade(two, ["mine0"], ["them9"])
    assert deal.status == "declined" and deal.outcome == ai.LINES["sore"]["old_school"]


def test_they_stop_listening_after_three_bad_offers_in_a_week(two):
    for wid in ("them0", "them1", "them5"):
        reply = _trade(two, ["mine11"], [wid])
        if reply.status == "proposed":  # they came back with a price; leave it
            deals.decline(two.db, reply, two.world.current_game_date)
            two.db.flush()
    assert _trade(two, ["mine0"], ["them9"]).outcome == ai.LINES["enough"]["old_school"]
    two.world.current_game_date = "2026-03-12"
    assert _trade(two, ["mine0"], ["them9"]).status == "completed"


def test_they_keep_enough_people_to_run_a_show(two):
    for n in (9, 10, 11):
        two.db.query(ContractDB).filter_by(wrestler_id=f"them{n}").one().status = "terminated"
    two.db.flush()
    deal = deals.propose_loan(two.db, two.world, "mine", "them", "them5", 4, 90_000)
    assert ai.answer(two.db, two.world, deal, two.log).outcome == ai.LINES["thin"]["old_school"]


def test_borrowing_costs_a_fee_they_name(two):
    deal = deals.propose_loan(two.db, two.world, "mine", "them", "them5", 4, 0)
    theirs = ai.answer(two.db, two.world, deal, two.log)
    fee = theirs.terms["fee"]
    assert theirs.proposer_federation_id == "them" and fee > 0
    deals.decline(two.db, theirs, two.world.current_game_date)
    two.db.flush()
    again = deals.propose_loan(two.db, two.world, "mine", "them", "them5", 4, fee)
    assert ai.answer(two.db, two.world, again, two.log).status == "active"
    assert _home(two, "them5") == "mine"


def test_a_joint_show_needs_a_fair_share_and_they_book_their_half(two):
    two.show("big", "mine", "2026-03-20", show_type="ppv", is_completed=False, is_canceled=False)
    deal = deals.propose_supershow(two.db, two.world, "mine", "them", "big", 40, 3)
    turned = ai.answer(two.db, two.world, deal, two.log)
    assert turned.status == "declined" and "% of the gate" in turned.outcome
    deal = deals.propose_supershow(two.db, two.world, "mine", "them", "big", 60, 3)
    assert ai.answer(two.db, two.world, deal, two.log).status == "active"
    assert ai.book_guest_halves(two.db, two.world, "2026-03-10") == 0  # too early
    assert ai.book_guest_halves(two.db, two.world, "2026-03-18") == 3
    assert ai.book_guest_halves(two.db, two.world, "2026-03-19") == 0  # already done
    rows = two.db.query(ShowSegmentDB).filter_by(show_id="big").all()
    assert {r.booked_by_federation_id for r in rows} == {"them"}


def test_they_come_to_you_now_and_then_the_same_way_every_time(two):
    def year():
        offers = []
        with two.db.begin_nested() as undo:
            for week in range(1, 53):
                day = ai.advance_game_date("2026-03-02", 7 * week)
                two.world.current_game_date = day
                for deal in ai.weekly_offers(two.db, two.world, day):
                    offers.append((day, deal.kind, deal.terms["said"], deals.deal_wrestler_ids(deal)))
                    deals.decline(two.db, deal, day)
            undo.rollback()
        return offers
    first = year()
    assert 3 <= len(first) <= 16
    assert {kind for _, kind, _, _ in first} == {"loan", "trade"}
    assert first == year()


def test_two_ai_promotions_cant_use_this(two):
    two.fed("third")
    with pytest.raises(ValueError, match="run by a player"):
        deals.propose_trade(two.db, two.world, "third", "them", [], ["them9"])


def test_the_deals_page_lists_ai_promotions_and_their_words(two):
    _trade(two, ["mine6"], ["them5"])
    page = deals.overview(two.db, two.world, "mine")
    assert [(p["name"], p["is_ai"]) for p in page["partners"]] == [("THEM", True)]
    assert page["waiting_on_you"] == 1
    assert page["deals"][0]["said"] and page["deals"][0]["with_ai"]
