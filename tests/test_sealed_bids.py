"""Sealed-bid night: a star's next deal in a league, settled with one secret bid each."""

import pytest

from game_service import league_rules, sealed_bid_service as sealed
from game_service.player_action_handler import PlayerActionHandler
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerActionDB, PlayerDB

TODAY, NIGHT = "2026-03-02", "2026-03-09"


@pytest.fixture
def league(small_api):
    s = small_api.small
    s.world.is_multiplayer = True
    s.fed("red", name="Red", is_npc=False, prestige=50)
    s.fed("blue", name="Blue", is_npc=False, prestige=75)
    s.fed("poor", name="Poor", budget=0)
    s.wrestler("ana", "red", salary=2000, popularity=90, morale=80, stats={"charisma": 90})
    s.wrestler("bo", "red", popularity=40)
    contract = s.db.query(ContractDB).filter_by(wrestler_id="ana").one()
    contract.status, contract.end_date = "expired", TODAY
    other = s.db.query(ContractDB).filter_by(wrestler_id="bo").one()
    other.status, other.end_date = "expired", TODAY
    small_api.player("r", fed="red")
    small_api.player("b", fed="blue")
    s.db.commit()
    sealed.tick(s.db, s.world, TODAY, s.log, s.tell)
    s.db.commit()
    return small_api


def settle(league):
    s = league.small
    s.world.current_game_date = NIGHT
    lines = sealed.tick(s.db, s.world, NIGHT, s.log, s.tell)
    s.db.commit()
    return lines


def signed(league, wid="ana"):
    return league.small.db.query(ContractDB).filter_by(wrestler_id=wid, status="active").first()


def test_only_the_star_goes_on_the_block_and_nobody_can_jump_the_queue(league):
    page = league.as_user("r").get("/federations/red/sealed-bids")
    assert [(o["name"], o["night"]) for o in page["open"]] == [("Ana", NIGHT)]
    s = league.small
    boss = s.db.query(PlayerDB).filter_by(user_id="r").one()
    act = PlayerActionDB(world_id="w", player_id=boss.id, action_type="sign_wrestler",
                         action_data={"wrestler_id": "ana", "federation_id": "red", "salary": 9000})
    with pytest.raises(ValueError, match="sealed-bid night"):
        PlayerActionHandler(s.db, s.world, s.log).execute(act)
    assert signed(league) is None


def test_the_best_bid_wins_and_the_others_stay_secret(league):
    worth = league.as_user("r").get("/federations/red/sealed-bids")["open"][0]["worth"]
    league.put("/federations/red/sealed-bids/ana", {"salary": worth * 1.02, "weeks": 26})
    mine = league.put("/federations/red/sealed-bids/ana", {"salary": worth * 1.05, "weeks": 26})["open"][0]["yours"]
    assert mine == {"salary": round(worth * 1.05, 2), "weeks": 26}
    assert league.as_user("b").get("/federations/blue/sealed-bids")["open"][0]["yours"] is None
    league.put("/federations/blue/sealed-bids/ana", {"salary": worth * 1.05, "weeks": 104})
    assert settle(league) == ["Sealed-bid night: Ana signs with Blue. The best of 2 bids took it."]  # prestige beats the home discount
    deal = signed(league)
    assert (deal.federation_id, deal.end_date) == ("blue", "2028-03-06")
    text, who = league.small.private[-1]
    assert who == {"federation_ids": ["red"]} and "finished 2 of 2" in text and "$" not in text
    assert league.get("/federations/blue/sealed-bids")["past"][0]["winner"] == "Blue"


def test_a_lowball_and_a_broke_ai_leave_her_a_free_agent(league):
    league.as_user("b").put("/federations/blue/sealed-bids/ana", {"salary": 100, "weeks": 52})
    assert "Nobody got close" in settle(league)[0]
    assert signed(league) is None and sealed.on_the_block(league.small.db, "w", "ana") is None


def test_the_cap_counts_when_you_bid_and_again_on_the_night(league):
    s = league.small
    league_rules.configure(s.world, salary_cap=10_000)
    s.db.commit()
    assert "cap" in league.as_user("b").put("/federations/blue/sealed-bids/ana", {"salary": 10_500, "weeks": 52}, 409)["message"]
    league.put("/federations/blue/sealed-bids/ana", {"salary": 9_900, "weeks": 52})
    s.wrestler("late", "blue", salary=5000)
    s.db.commit()
    settle(league)
    assert signed(league) is None and any("thrown out" in t for t, _ in s.private)


def test_a_bid_can_be_withdrawn_and_strangers_see_nothing(league):
    league.as_user("b").put("/federations/blue/sealed-bids/ana", {"salary": 9000, "weeks": 52})
    assert league.delete("/federations/blue/sealed-bids/ana")["open"][0]["yours"] is None
    league.delete("/federations/blue/sealed-bids/ana", 409)
    league.get("/federations/red/sealed-bids", 403)


def test_solo_worlds_and_leagues_that_say_no_have_no_nights(small_api):
    s = small_api.small
    s.fed("red", is_npc=False)
    ana = s.wrestler("ana", "red", popularity=90)
    assert not sealed.is_star(s.world, ana)
    s.world.is_multiplayer = True
    small_api.player("r", fed="red")
    assert sealed.is_star(s.world, ana)
    league_rules.configure(s.world, sealed_bids=False)
    assert not sealed.is_star(s.world, ana)


def test_a_real_week_ends_with_a_signature(league):
    s = league.small
    worth = league.as_user("b").get("/federations/blue/sealed-bids")["open"][0]["worth"]
    league.put("/federations/blue/sealed-bids/ana", {"salary": worth * 1.3, "weeks": 52})
    for _ in range(7):
        WorldTicker(s.db, "w").tick()
    assert signed(league).federation_id == "blue"
    assert s.db.get(GameFederationDB, "blue") and s.db.get(GameWrestlerDB, "ana").is_active
