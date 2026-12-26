"""Dare another promoter: a quarter to hit the same target."""

import pytest

from game_service import pact_service as pacts
from models.game_models import GameFederationDB, PromotionPactDB, RivalPromoterDB

URL, THEIRS = "/federations/raw/pacts", "/federations/nxt/pacts"


@pytest.fixture
def two(small_api):
    small = small_api.small
    for fid in ("raw", "nxt"):
        small.fed(fid, is_npc=False, momentum=50, budget=100_000)
        small_api.player(fid, fed=fid)
        small.wrestler(f"{fid}1", fid)
        small.wrestler(f"{fid}2", fid)
    small.fed("ecw")
    small.add(RivalPromoterDB(world_id="w", federation_id="ecw", name="Rex", style="shark", catchphrase="x",
                              respects="x", despises="x"))
    small.db.commit()
    return small


def _dare(api, small, measure, goal):
    pact = api.as_user("raw").post(URL, {"pact_kind": "dare", "partner_federation_id": "nxt", "measure": measure,
                                         "goal": goal}, 201)["pacts"][0]
    api.as_user("nxt").put(f"{THEIRS}/{pact['id']}", {"yes": True})
    small.db.expire_all()
    return small.db.get(PromotionPactDB, pact["id"])


def _show(small, fed, n, day, rating=3.0, fans=1000, stars=()):
    show = small.show(f"{fed}{n}", fed, day, is_completed=True, overall_rating=rating, attendance=fans)
    for i, mark in enumerate(stars):
        small.match(f"{fed}{n}{i}", [f"{fed}1"], [f"{fed}2"], show.id, match_rating=mark)


def _end(small, pact):
    small.world.current_game_date = pact.ends_on
    pacts.tick(small.db, small.world, pact.ends_on, small.log, small.tell)
    small.db.commit()


def test_whoever_hits_the_target_gets_the_trophy(small_api, two):
    pact = _dare(small_api, two, "classics", 2)
    assert pact.ends_on == "2026-06-02"
    _show(two, "raw", 1, "2026-03-10", stars=(4.0, 4.5, 3.9))
    _show(two, "nxt", 1, "2026-03-10", stars=(4.2,))
    _show(two, "nxt", 2, "2026-03-02", stars=(5.0, 5.0))    # before it began
    two.world.current_game_date = "2026-03-15"
    two.db.commit()
    assert small_api.as_user("raw").get(URL)["pacts"][0]["standing"] == {"you": 2, "them": 1}
    _end(two, pact)
    assert pact.result["winner_id"] == "raw" and pact.result["hit"]
    assert pact.outcome.endswith("RAW did it, and NXT fell short.")
    assert two.db.get(GameFederationDB, "raw").momentum == 53 and two.db.get(GameFederationDB, "nxt").momentum == 50
    assert small_api.get(URL)["trophies"] == 1
    assert small_api.as_user("nxt").get(THEIRS)["trophies"] == 0


def test_if_both_miss_whoever_got_closer_wins(small_api, two):
    pact = _dare(small_api, two, "fans", 50_000)
    _show(two, "raw", 1, "2026-03-10", fans=4000)
    _show(two, "nxt", 1, "2026-03-10", fans=5000)
    _end(two, pact)
    assert pact.result["winner_id"] == "nxt" and not pact.result["hit"] and "NXT got closer" in pact.outcome


def test_money_counts_from_the_start_and_stays_private(small_api, two):
    pact = _dare(small_api, two, "money", 10_000)
    two.db.get(GameFederationDB, "raw").budget = 115_000
    two.db.get(GameFederationDB, "nxt").budget = 90_000
    two.db.commit()
    assert small_api.as_user("raw").get(URL)["pacts"][0]["standing"] == {"you": 15_000, "them": None}
    _end(two, pact)
    assert pact.result["winner_id"] == "raw"


def test_level_means_no_trophy_and_targets_have_limits(small_api, two):
    pact = _dare(small_api, two, "rating", 3.5)
    _end(two, pact)
    assert "winner_id" not in pact.result and "Dead level" in pact.outcome
    for bad in ({"measure": "rating", "goal": 6}, {"measure": "fans", "goal": 1}, {"goal": 3}):
        small_api.as_user("raw").post(URL, {"pact_kind": "dare", "partner_federation_id": "nxt", **bad}, 409)


def test_ai_promoters_turn_down_the_impossible(small_api, two):
    body = {"pact_kind": "dare", "partner_federation_id": "ecw", "measure": "classics", "goal": 100}
    view = small_api.as_user("raw").post(URL, body, 201)
    assert view["pacts"][0]["status"] == "declined" and "Nobody hits that" in view["pacts"][0]["outcome"]
    two.wrestler("ecw1", "ecw")
    two.wrestler("ecw2", "ecw")
    _show(two, "ecw", 1, "2026-02-20", stars=(4.0, 4.0, 4.0))
    two.db.commit()
    assert small_api.post(URL, {**body, "goal": 4}, 201)["pacts"][0]["status"] == "active"
