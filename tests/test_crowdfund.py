"""Crowdfunded cards: what fans will pay, the money landing or not, and the promise kept or broken."""

from datetime import date, timedelta

import pytest

from game_service import crowdfund_service as cf
from game_service import world_notes
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, StorylineDB, StorylineParticipantDB


@pytest.fixture
def war(small):
    small.war = small.fed("war", is_npc=False, budget=100_000, prestige=50, momentum=50)
    for n, pop in enumerate((90, 85, 40, 35)):
        small.wrestler(f"w{n}", fed="war", popularity=pop, gender="male")
    small.day = "2026-03-02"
    return small


def _go(small, matches=(("w0", "w1"),), aim="modest"):
    cf.start(small.db, small.world, small.war, matches, aim)


def _days(small, count):
    for _ in range(count):
        small.day = (date.fromisoformat(small.day) + timedelta(days=1)).isoformat()
        small.world.current_game_date = small.day
        cf.daily(small.db, small.world, small.day, small.log, small.tell)
    return world_notes.load(small.db, "w", cf.KEY)["war"]["now"]


def _card(small, pairs, rating=4.0):
    sid = f"card-{small.day}"
    small.show(sid, "war", day=small.day, is_completed=True)
    for n, (a, b) in enumerate(pairs):
        small.match(f"{sid}-{n}", [a], [b], show=sid, position=n + 1, match_rating=rating)


def test_big_names_feuds_and_new_matches_are_worth_more(war):
    def value(a, b):
        return cf.appeal(war.db, war.day, (war.db.get(GameWrestlerDB, a), war.db.get(GameWrestlerDB, b)))

    first = value("w0", "w1")
    assert first > 2 * value("w2", "w3")
    war.show("old", "war", day="2026-02-20", is_completed=True)
    war.match("seen", ["w0"], ["w1"], show="old")
    assert value("w0", "w1") < first * 0.5
    war.add(StorylineDB(id="s", world_id="w", name="S", storyline_type="feud", status="active"))
    before = value("w2", "w3")
    for w in ("w2", "w3"):
        war.add(StorylineParticipantDB(storyline_id="s", wrestler_id=w, role="lead"))
    assert value("w2", "w3") == pytest.approx(before * 1.5)


def test_a_modest_target_is_met_and_the_card_is_owed(war):
    _go(war)
    now = _days(war, cf.DAYS)
    assert now["status"] == "owed" and now["raised"] >= now["target"]
    assert war.war.budget == 100_000 + now["raised"] and "You owe them the card" in war.private[-1][0]
    war.day = (date.fromisoformat(war.day) + timedelta(days=5)).isoformat()
    _card(war, [("w1", "w0")])
    now = _days(war, 1)
    assert now["status"] == "delivered" and war.war.prestige == 52 and war.db.get(GameWrestlerDB, "w1").popularity == 88
    with pytest.raises(ValueError, match="need a break"):
        _go(war)


def test_a_target_out_of_reach_costs_nobody_anything(war):
    _go(war, aim="bold")
    war.db.get(GameWrestlerDB, "w0").popularity = 10
    now = _days(war, cf.DAYS)
    assert now["status"] == "missed" and war.war.budget == 100_000 and war.war.prestige == 50


def test_every_match_has_to_be_on_the_same_show(war):
    _go(war, (("w0", "w1"), ("w2", "w3")))
    assert _days(war, cf.DAYS)["status"] == "owed"
    war.day = "2026-04-06"
    _card(war, [("w0", "w1")])
    war.day = "2026-04-13"
    _card(war, [("w2", "w3")])
    assert _days(war, 1)["status"] == "owed"
    _card(war, [("w0", "w1"), ("w2", "w3")], rating=2.0)
    assert _days(war, 1)["status"] == "delivered" and war.war.prestige == 50  # kept, but nobody raved


def test_a_broken_promise_costs_the_money_and_the_name(war):
    _go(war)
    raised = _days(war, cf.DAYS)["raised"]
    assert _days(war, cf.DELIVER_DAYS)["status"] == "owed"
    assert _days(war, 1)["status"] == "broken"
    assert war.war.budget == 100_000 and war.war.prestige == 46 and war.war.momentum == 40 and raised > 0


def test_injuries_stop_pledges_and_hold_the_deadline(war):
    _go(war)
    star = war.db.get(GameWrestlerDB, "w0")
    star.is_injured = True
    assert _days(war, 5)["raised"] == 0
    star.is_injured = False
    now = _days(war, 23)
    assert now["status"] in ("owed", "missed")
    if now["status"] == "missed":
        return
    star.is_injured = True
    assert _days(war, 3)["by"] == (date.fromisoformat(now["by"]) + timedelta(days=3)).isoformat()


def test_letting_one_of_them_go(war):
    _go(war)
    war.db.query(ContractDB).filter_by(wrestler_id="w1").one().status = "terminated"
    war.db.flush()
    assert _days(war, 1)["status"] == "off" and war.war.prestige == 50


@pytest.mark.parametrize("matches,says", [
    ((), "one to 3"), ((("w0", "w0"),), "nobody twice"), ((("w0", "w1"), ("w1", "w2")), "nobody twice"), ((("w0", "x"),), "signed to you"),
])
def test_cards_nobody_can_promise(war, matches, says):
    with pytest.raises(ValueError, match=says):
        _go(war, matches)


def test_over_the_routes(small_api):
    small = small_api.small
    small.fed("war", is_npc=False)
    small.fed("riv", is_npc=False)
    for n in range(4):
        small.wrestler(f"w{n}", fed="war", popularity=60 + n)
    small_api.player("boss", fed="war")
    small_api.player("other", fed="riv")
    small.db.commit()
    small_api.as_user("boss")
    path = "/federations/war/crowdfund"
    assert [w["name"] for w in small_api.get(path)["roster"]] == ["W3", "W2", "W1", "W0"]
    quote = small_api.post(f"{path}/quote", {"matches": [["w0", "w1"]]})
    assert quote["modest"] < quote["fair"] < quote["bold"]
    assert small_api.get(path)["now"] is None
    seen = small_api.post(path, {"matches": [["w0", "w1"]], "aim": "fair"})
    assert seen["now"]["target"] == quote["fair"] and seen["now"]["matches"] == ["W0 against W1"] and "roster" not in seen
    small_api.post(path, {"matches": [["w2", "w3"]], "aim": "fair"}, status=409)
    small_api.as_user("other").get(path, status=403)
    assert small.db.get(GameFederationDB, "war").budget == 500_000
