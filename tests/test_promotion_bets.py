"""Promotion against promotion, with stakes: a four-week bet on whose shows are better."""

import pytest

from game_service import pact_service as pacts
from game_service import show_service
from game_service.world_ticker import WorldTicker
from models.game_models import (
    ContractDB, GameFederationDB, PromoterDealDB, PromotionPactDB, RivalPromoterDB, RivalStandingDB, ShowDB,
    WorldNewsDB,
)

URL, THEIRS = "/federations/raw/pacts", "/federations/nxt/pacts"


@pytest.fixture
def two(small_api):
    """Two promotions run by players and one run by AI."""
    small = small_api.small
    for fid in ("raw", "nxt"):
        small.fed(fid, is_npc=False, momentum=50)
        small_api.player(fid, fed=fid)
        for i in range(3):
            small.wrestler(f"{fid}{i}", fid, popularity=50 + i)
    small.fed("ecw", momentum=50)
    small.add(RivalPromoterDB(world_id="w", federation_id="ecw", name="Rex Gold", style="shark", catchphrase="x",
                              respects="x", despises="x"))
    small.db.commit()
    return small


def _offer(api, status=201, **kw):
    return api.as_user("raw").post(URL, {"pact_kind": "bet", "partner_federation_id": "nxt", "stake": "dark", **kw}, status)


def _run(small, ratings, start="2026-03-03"):
    """Give each promotion shows with these ratings, a week apart, and move to the end of the bet."""
    for fid, marks in ratings.items():
        for i, mark in enumerate(marks):
            small.show(f"{fid}-{i}", fid, pacts._after(start, 7 * i), is_completed=True, overall_rating=mark)
    small.world.current_game_date = pacts._after(start, 28)


def _tick(small):
    pacts.tick(small.db, small.world, small.world.current_game_date, small.log, small.tell)


def _start(api, small, **kw):
    pact = _offer(api, **kw)["pacts"][0]
    assert api.as_user("nxt").put(f"{THEIRS}/{pact['id']}", {"yes": True})["pacts"][0]["status"] == "active"
    small.db.expire_all()
    return small.db.get(PromotionPactDB, pact["id"])


def test_the_other_promoter_has_to_say_yes(small_api, two):
    pact = _offer(small_api)["pacts"][0]
    assert pact["status"] == "proposed" and pact["with"] == "NXT" and pact["yours"]
    _offer(small_api, 409)                                              # one offer at a time
    small_api.put(f"{URL}/{pact['id']}", {"yes": True}, 409)            # not yours to answer
    small_api.as_user("nxt").delete(f"{THEIRS}/{pact['id']}", 409)
    assert small_api.put(f"{THEIRS}/{pact['id']}", {"yes": False})["pacts"][0]["status"] == "declined"
    again = _offer(small_api)["pacts"][0]
    assert small_api.delete(f"{URL}/{again['id']}")["pacts"][0]["status"] == "withdrawn"
    small_api.as_user("nxt").get(URL, 403)


def test_the_loser_goes_dark_for_a_week(small_api, two):
    pact = _start(small_api, two)
    assert (pact.starts_on, pact.ends_on) == ("2026-03-03", "2026-03-31")
    _run(two, {"raw": [3.0, 4.0], "nxt": [3.0, 3.2]})
    two.show("tv", "nxt", "2026-04-08")
    two.show("big", "nxt", "2026-04-09", show_type="ppv")
    _tick(two)
    assert pact.status == "settled" and pact.result["winner_id"] == "raw"
    assert (pact.result["dark_from"], pact.result["dark_to"]) == ("2026-04-06", "2026-04-12")
    assert two.db.get(ShowDB, "tv").is_canceled and not two.db.get(ShowDB, "big").is_canceled
    assert (two.db.get(GameFederationDB, "raw").momentum, two.db.get(GameFederationDB, "nxt").momentum) == (54, 46)
    with pytest.raises(ValueError, match="lost a bet"):
        show_service.create_show(two.db, "w", "nxt", "Sneaky", game_date="2026-04-10")
    show_service.create_show(two.db, "w", "nxt", "After", game_date="2026-04-13")
    show_service.create_show(two.db, "w", "raw", "Winner", game_date="2026-04-10")
    assert "RAW won the bet, 3.50 stars to 3.10." in two.private[-1][0]
    assert two.db.query(WorldNewsDB).count() == 1


def test_the_loser_lends_a_star(small_api, two):
    pact = _start(small_api, two, stake="star", mine="raw2", theirs="nxt2")
    _run(two, {"raw": [3.0, 3.0], "nxt": [4.0, 4.0]})
    _tick(two)
    assert pact.status == "settled" and "Raw2 joins them" in pact.outcome
    loan = two.db.query(PromoterDealDB).one()
    assert loan.status == "active" and loan.terms["fee"] == 0 and loan.ends_on == "2026-04-28"
    assert two.db.query(ContractDB).filter_by(wrestler_id="raw2", federation_id="nxt", status="active").count() == 1


def test_a_booked_star_is_waited_for_then_someone_else_goes(small_api, two):
    pact = _start(small_api, two, stake="star", mine="raw2", theirs="nxt2")
    _run(two, {"raw": [3.0, 3.0], "nxt": [4.0, 4.0]})
    two.title("belt", "raw", "raw2")
    _tick(two)
    assert pact.status == "collecting" and two.db.query(PromoterDealDB).count() == 0
    two.world.current_game_date = pacts._after(pact.ends_on, 14)
    _tick(two)
    assert pact.status == "settled" and pact.result["wrestler_id"] == "raw1"


def test_a_tie_or_too_few_shows_means_nobody_pays(small_api, two):
    pact = _start(small_api, two)
    _run(two, {"raw": [3.0, 3.0], "nxt": [3.0, 3.0]})
    _tick(two)
    assert pact.status == "settled" and "winner_id" not in pact.result
    two.world.current_game_date = "2026-05-01"
    two.db.commit()
    other = _start(small_api, two)
    _run(two, {}, "2026-05-02")
    two.show("one", "raw", "2026-05-04", is_completed=True, overall_rating=4.0)
    _tick(two)
    assert other.status == "void"


def test_champions_and_strangers_can_not_be_staked(small_api, two):
    two.title("belt", "nxt", "nxt2")
    two.db.commit()
    _offer(small_api, 409, stake="star", mine="raw2", theirs="nxt2")
    _offer(small_api, 409, stake="star", mine="nxt1", theirs="nxt1")
    _offer(small_api, 409, stake=None)
    assert _offer(small_api, stake="star", mine="raw2", theirs="nxt1")["pacts"][0]["their_star"] == "Nxt1"


@pytest.mark.parametrize("style,regard,ours,stake,yes", [
    ("shark", 0, 4.0, "dark", True), ("shark", 0, 2.0, "dark", False), ("upstart", -90, 1.0, "dark", True),
    ("showman", -90, 4.0, "dark", False), ("old_school", 0, 1.0, "dark", True), ("old_school", 50, 1.0, "star", False),
])
def test_ai_promoters_answer_by_who_they_are(two, style, regard, ours, stake, yes):
    two.show("a", "raw", "2026-02-20", is_completed=True, overall_rating=3.0)
    two.show("b", "ecw", "2026-02-20", is_completed=True, overall_rating=ours)
    pact = PromotionPactDB(terms={"stake": stake})
    said = pacts._bet_ai(two.db, two.world, pact, two.db.get(GameFederationDB, "raw"),
                         two.db.get(GameFederationDB, "ecw"), style, regard)
    assert said[0] is yes and said[1]


def test_an_ai_promoter_plays_loses_and_goes_dark(small_api, two):
    view = small_api.as_user("raw").post(URL, {"pact_kind": "bet", "partner_federation_id": "ecw", "stake": "dark"}, 201)
    assert view["pacts"][0]["status"] == "active" and "Easy money" in view["pacts"][0]["outcome"]
    two.db.expire_all()
    pact = two.db.query(PromotionPactDB).one()
    _run(two, {"raw": [4.0, 4.0], "ecw": [3.0, 3.0]})
    _tick(two)
    assert two.db.query(RivalStandingDB).filter_by(
        rival_federation_id="ecw", player_federation_id="raw").one().regard == pacts.SORE
    two.world.current_game_date = pact.result["dark_from"]
    two.db.flush()
    ticker = WorldTicker(two.db, "w")
    before = two.db.query(ShowDB).count()
    ticker._npc_book_weekly_show(two.db.get(GameFederationDB, "ecw"))
    assert two.db.query(ShowDB).count() == before and "off the air" in ticker.events[-1]


def test_old_offers_lapse(small_api, two):
    _offer(small_api)
    two.world.current_game_date = "2026-03-10"
    _tick(two)
    two.db.flush()
    assert two.db.query(PromotionPactDB).one().status == "expired"
