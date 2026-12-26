"""Name rights: a name a promotion gave or bought stays with it, and whoever leaves buys it back or starts again."""

import pytest

from game_service import name_rights_service as rights
from game_service import repackage_service, world_notes
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, GimmickHistoryDB


@pytest.fixture
def town(small):
    small.fed("war", budget=1_000_000, is_npc=False)
    small.fed("rival", budget=1_000_000)
    small.wrestler("vic", fed="war", popularity=80, morale=70)
    small.wrestler("low", fed="war", popularity=30, morale=20)
    small.vic, small.war = small.db.get(GameWrestlerDB, "vic"), small.db.get(GameFederationDB, "war")
    small.rival = small.db.get(GameFederationDB, "rival")
    return small


def _moves_to(small, wid, fed):
    small.db.get(ContractDB, f"c-{wid}").federation_id = fed
    small.db.flush()


def _day(small, today):
    small.world.current_game_date = today
    return rights.daily(small.db, small.world, today, small.log, small.tell)


def test_buying_a_name_takes_money_and_goodwill(town):
    rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    assert town.war.budget == 1_000_000 - 45_000
    with pytest.raises(ValueError, match="already"):
        rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    with pytest.raises(ValueError, match="happy enough"):
        rights.buy_from_wrestler(town.db, town.world, town.war, town.db.get(GameWrestlerDB, "low"))
    with pytest.raises(ValueError, match="signed to you"):
        rights.buy_from_wrestler(town.db, town.world, town.rival, town.vic)


def test_a_name_from_a_repackage_belongs_to_the_promotion(town):
    repackage_service.repackage(town.db, town.world, town.war, town.vic, name="The Reaper", alignment="heel", archetype=None)
    assert [r["name"] for r in rights.view(town.db, town.world, town.war)["owned"]] == ["The Reaper"]


def test_a_star_who_leaves_is_worth_buying_back(town):
    rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    _day(town, "2026-03-03")
    _moves_to(town, "vic", "rival")
    before = town.war.budget
    assert _day(town, "2026-03-04") == []
    assert town.vic.name == "Vic"
    assert town.war.budget == before + 45_000
    assert "until 2026-03-18" in town.private[0][0] and set(town.private[0][1]["federation_ids"]) == {"war", "rival"}
    assert rights.view(town.db, town.world, town.war)["owned"] == []


def test_a_name_that_isnt_for_sale_is_left_behind(town):
    rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    rights.set_for_sale(town.db, town.world, town.war, town.vic, False)
    _moves_to(town, "vic", "rival")
    said = _day(town, "2026-03-04")
    assert said == [f"Vic is now {town.vic.name}."] and town.vic.name != "Vic"
    assert town.vic.popularity == 71  # part of the following goes with the name
    assert world_notes.load(town.db, "w", rights.KEY) == {}
    old = town.db.query(GimmickHistoryDB).filter_by(wrestler_id="vic", is_active=False).one()
    assert old.gimmick_name == "Vic" and old.reason_for_change == repackage_service.NEW_NAME


def test_a_player_has_two_weeks(town):
    town.rival.is_npc = False
    rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    _moves_to(town, "vic", "rival")
    _day(town, "2026-03-04")
    assert rights.view(town.db, town.world, town.rival)["settle"][0]["until"] == "2026-03-18"
    _day(town, "2026-03-17")
    assert town.vic.name == "Vic"
    _day(town, "2026-03-18")
    assert town.vic.name != "Vic"


def test_coming_home_stops_the_clock(town):
    town.rival.is_npc = False
    rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    _moves_to(town, "vic", "rival")
    _day(town, "2026-03-04")
    _moves_to(town, "vic", "war")
    _day(town, "2026-03-20")
    assert town.vic.name == "Vic" and "until" not in world_notes.load(town.db, "w", rights.KEY)["vic"]


def test_ai_promotions_buy_a_star_a_month(town):
    town.wrestler("big", fed="rival", popularity=90, morale=70)
    town.wrestler("next", fed="rival", popularity=75, morale=70)
    _day(town, "2026-04-01")
    assert set(world_notes.load(town.db, "w", rights.KEY)) == {"big"}
    _day(town, "2026-05-01")
    assert set(world_notes.load(town.db, "w", rights.KEY)) == {"big", "next"}


def test_the_routes_and_who_may_use_them(small_api):
    small = small_api.small
    for fed in ("war", "rival"):
        small.fed(fed, budget=1_000_000, is_npc=False)
    small.wrestler("vic", fed="war", popularity=80, morale=70)
    small.wrestler("star", fed="war", morale=70)
    small_api.player("boss", fed="war")
    small_api.player("other", fed="rival")
    small_api.player("me", wrestler="star")
    small.db.commit()
    small_api.as_user("other")
    small_api.post("/federations/war/name-rights/vic/buy", status=403)
    small_api.as_user("boss")
    assert [b["name"] for b in small_api.get("/federations/war/name-rights")["buyable"]] == ["Vic"]  # never a player's own
    small_api.post("/federations/war/name-rights/star/buy", status=409)
    assert small_api.post("/federations/war/name-rights/vic/buy")["owned"][0]["for_sale"]
    assert not small_api.put("/federations/war/name-rights/vic", {"for_sale": False})["owned"][0]["for_sale"]
    _moves_to(small, "vic", "rival")
    small.db.commit()
    small_api.as_user("other")
    small_api.post("/federations/rival/name-rights/vic/buy", status=409)
    small_api.post("/federations/rival/name-rights/vic/new-name", {"name": "vic"}, status=409)
    small_api.post("/federations/rival/name-rights/vic/new-name", {"name": "Star"}, status=409)
    assert small_api.post("/federations/rival/name-rights/vic/new-name", {"name": "Victor Vale"})["settle"] == []
    assert small.db.get(GameWrestlerDB, "vic").name == "Victor Vale"


def test_the_day_runs_it(town):
    rights.buy_from_wrestler(town.db, town.world, town.war, town.vic)
    rights.set_for_sale(town.db, town.world, town.war, town.vic, False)
    _moves_to(town, "vic", "rival")
    WorldTicker(town.db, "w").tick()
    assert town.vic.name != "Vic"
