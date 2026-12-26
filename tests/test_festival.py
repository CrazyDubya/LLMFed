"""Festival week: everyone in one region, one crowd to split, and a best show at the end."""

import pytest

from game_service import crowd_memory_service, saturation_service
from game_service import festival_service as festival
from game_service.world_ticker import WorldTicker
from models.game_models import GameFederationDB, GameWrestlerDB, ShowDB


@pytest.fixture
def town(small):
    """Two promotions and the Monday the festival starts: May 4, 2026."""
    small.fed("war", budget=1_000_000, prestige=40, is_npc=False)
    small.fed("rival", budget=1_000_000, prestige=60)
    for fed in ("war", "rival"):
        for n in range(4):
            small.wrestler(f"{fed}{n}", fed=fed, popularity=50 + n)
    small.world.current_game_date = "2026-05-04"
    small.here = festival.week(small.world, 2026)
    small.war, small.rival = small.db.get(GameFederationDB, "war"), small.db.get(GameFederationDB, "rival")
    return small


def _show(small, sid, fed, day="2026-05-05", **kw):
    return small.show(sid, fed, day=day, capacity=5000, **kw)


def test_one_week_a_year_somewhere_different(town):
    assert (town.here["from"], town.here["to"]) == ("2026-05-04", "2026-05-10")
    assert festival.week(town.world, 2026) == town.here
    assert len({festival.week(town.world, y)["region"] for y in range(2026, 2046)}) >= 4
    assert festival._on(town.world, "2026-05-11") is None and festival._on(town.world, "2026-05-10")


def test_the_crowd_is_split_by_pull(town):
    region = town.here["region"]
    a, b = _show(town, "a", "war", region=region), _show(town, "b", "rival", region=region)
    small, big = festival.fill_change(town.db, a), festival.fill_change(town.db, b)
    assert small < festival.GOOD_YEAR < big
    town.world.current_game_date = "2026-05-03"
    festival.take_booth(town.db, town.world, town.war, ["war3", "war2"])
    assert festival.fill_change(town.db, a) > small and festival.fill_change(town.db, b) < big
    assert town.war.budget == 990_000 and town.db.get(GameWrestlerDB, "war3").popularity == 55
    other = next(r for r in festival.REGIONS if r != region)
    assert festival.fill_change(town.db, _show(town, "c", "war", region=other)) is None
    assert festival.fill_change(town.db, _show(town, "d", "war", region=region, show_type="ppv")) is None


def test_the_region_doesnt_tire_that_week(town):
    region = town.here["region"]
    for n in range(9):
        _show(town, f"s{n}", "rival", day="2026-05-04", region=region)
    last = _show(town, "last", "war", day="2026-05-08", region=region)
    after = _show(town, "after", "war", day="2026-05-12", region=region)
    assert saturation_service.fill_change(town.db, last, town.war) == 0.0
    assert saturation_service.fill_change(town.db, after, town.war) < 0


def test_ai_shows_go_and_players_choose(town):
    ai, mine = _show(town, "ai", "rival", day="2026-05-04"), _show(town, "mine", "war", day="2026-05-04")
    festival.daily(town.db, town.world, "2026-05-04", town.log, town.tell)
    assert ai.region == town.here["region"] and ai.venue_cost and mine.region is None
    festival.move_here(town.db, town.world, mine)
    assert mine.region == town.here["region"]
    assert crowd_memory_service.market_of(mine, town.war) == town.here["region"]
    with pytest.raises(ValueError, match="stay at home"):
        festival.move_here(town.db, town.world, _show(town, "ppv", "war", show_type="ppv"))
    with pytest.raises(ValueError, match="isn't in festival week"):
        festival.move_here(town.db, town.world, _show(town, "june", "war", day="2026-06-05"))


def test_it_is_announced_and_a_booth_has_to_be_early(town):
    town.world.current_game_date = "2026-04-05"
    with pytest.raises(ValueError, match="four weeks"):
        festival.take_booth(town.db, town.world, town.war, ["war1"])
    assert "Festival week is in the" in festival.daily(town.db, town.world, "2026-04-06", town.log, town.tell)[0]
    assert town.private[-1][1] == {"federation_ids": ["war"]}
    town.world.current_game_date = "2026-05-05"
    with pytest.raises(ValueError, match="too late"):
        festival.take_booth(town.db, town.world, town.war, ["war1"])


def test_the_best_show_wins_the_week_once(town):
    region = town.here["region"]
    _show(town, "good", "war", region=region, is_completed=True, overall_rating=4.2, attendance=3000)
    _show(town, "fine", "rival", region=region, is_completed=True, overall_rating=3.1, attendance=5000)
    said = festival.daily(town.db, town.world, "2026-05-12", town.log, town.tell)
    assert "Good by War is the show of the festival" in said[0] and "8,000 fans" in said[0]
    assert (town.war.prestige, town.war.momentum) == (42, 58)
    assert festival.daily(town.db, town.world, "2026-05-12", town.log, town.tell) == []
    town.world.current_game_date = "2026-05-12"
    seen = festival.view(town.db, town.world, town.war)
    assert seen["from"].startswith("2027") and seen["past"][0]["show"] == "Good"


def test_the_day_runs_it(town):
    town.world.current_game_date = "2026-05-03"
    town.db.flush()
    WorldTicker(town.db, "w").tick()
    assert festival._booths(town.db, "w", "2026").keys() == {"rival"}


def test_the_routes(small_api):
    small = small_api.small
    small.fed("war", budget=50_000, is_npc=False)
    small.fed("rival", is_npc=False)
    small.wrestler("vic", fed="war")
    small.world.current_game_date = "2026-04-20"
    small.show("tv", "war", day="2026-05-05")
    small_api.player("boss", fed="war")
    small_api.player("other", fed="rival")
    small.db.commit()
    small_api.as_user("other")
    small_api.get("/federations/war/festival", status=403)
    small_api.post("/federations/rival/festival/shows/tv", status=404)
    small_api.as_user("boss")
    seen = small_api.get("/federations/war/festival")
    assert seen["soon"] and seen["shows"][0]["can_move"] and seen["town"] == []
    assert small_api.post("/federations/war/festival/shows/tv")["town"][0]["share"] == 100
    small_api.post("/federations/war/festival/booth", {"wrestler_ids": ["nobody"]}, status=409)
    assert small_api.post("/federations/war/festival/booth", {"wrestler_ids": ["vic"]})["booth"]["taken"]
    assert small.db.get(ShowDB, "tv").region == seen["region"]
