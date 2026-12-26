"""Win a contract: nine hopefuls, one sent home a week, watchers vote."""

import pytest

from game_service import contest_service as contests, league_rules
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB


@pytest.fixture
def on_air(small_api):
    s = small_api.small
    s.fed("red", name="Red", is_npc=False, budget=100_000)
    s.fed("blue", name="Blue", is_npc=False)
    for user, fed in (("r", "red"), ("b", "blue")):
        small_api.player(user, fed=fed)
    s.db.commit()
    small_api.as_user("r").post("/federations/red/contest", {"title": "The  Long Shot"}, 201)
    return small_api


def look(api, user="r"):
    return api.as_user(user).get("/worlds/w/contests")["contests"][0]


def week(api):
    s = api.small
    s.world.current_game_date = contests._after(s.world.current_game_date, 7)
    lines = contests.tick(s.db, s.world, s.world.current_game_date, s.log, s.tell)
    s.db.commit()
    return lines


def test_week_one_scores_everybody_and_puts_two_up(on_air):
    now = look(on_air)
    assert (now["title"], now["week"], len(now["hopefuls"]), now["closes"]) == ("The Long Shot", 1, 9, "2026-03-09")
    lowest = {h["id"] for h in now["hopefuls"][-2:]}
    assert set(now["bottom"]) == lowest and now["challenge"]["tests"]
    assert on_air.small.db.get(GameFederationDB, "red").budget == 98_500
    on_air.post("/federations/red/contest", {}, 409)


def test_votes_move_it_and_the_promoter_may_not_vote(on_air):
    keep = look(on_air)["bottom"][1]
    on_air.post("/worlds/w/contests/red/vote", {"wrestler_id": keep}, 409)
    on_air.as_user("b").post("/worlds/w/contests/red/vote", {"wrestler_id": look(on_air)["hopefuls"][0]["id"]}, 409)
    assert on_air.as_user("b").post("/worlds/w/contests/red/vote", {"wrestler_id": keep})["contests"][0]["your_vote"] == keep
    s = on_air.small
    everyone = contests._all(s.db, "w")
    a, b = everyone["red"]["bottom"]
    for side in (a, b):  # five votes one way beat what the fans think
        contest = {**everyone["red"], "votes": {f"u{i}": side for i in range(5)}}
        assert contests._keep(s.db, s.world, "red", contest) == side
    on_air.as_user("stranger").post("/worlds/w/contests/red/vote", {"wrestler_id": keep}, 404)


def test_the_promoter_overrules_once(on_air):
    keep = look(on_air)["bottom"][1]
    on_air.as_user("r").post("/federations/red/contest/save", {"wrestler_id": keep})
    other = next(w for w in look(on_air)["bottom"] if w != keep)
    assert "overruled" in week(on_air)[0]
    now = look(on_air)
    assert [h["id"] for h in now["hopefuls"] if h["out"]] == [other] and now["week"] == 2
    on_air.post("/federations/red/contest/save", {"wrestler_id": now["bottom"][0]}, 409)


def test_eight_weeks_later_somebody_signs(on_air):
    s = on_air.small
    lines = [week(on_air)[0] for _ in range(8)]
    assert "signs with Red" in lines[-1] and week(on_air) == []
    now = look(on_air)
    deal = s.db.query(ContractDB).filter_by(wrestler_id=now["winner"], status="active").one()
    assert (deal.federation_id, deal.salary_weekly) == ("red", 800)
    people = [s.db.get(GameWrestlerDB, h["id"]) for h in now["hopefuls"]]
    assert sum(w.is_active for w in people) == 3 and s.db.get(GameWrestlerDB, now["winner"]).popularity >= 30
    assert s.db.get(GameFederationDB, "red").budget == 100_000 - 8 * 1500
    assert "One contest a year" in on_air.as_user("r").post("/federations/red/contest", {}, 409)["message"]


def test_no_room_at_the_end_leaves_a_free_agent(on_air):
    s = on_air.small
    s.world.is_multiplayer = True
    for i in range(3):
        s.wrestler(f"m{i}", "red")
    league_rules.configure(s.world, roster_min=0, roster_max=3)
    s.db.commit()
    for _ in range(8):
        last = week(on_air)[0]
    assert "has no room" in last and any("no room" in t for t, _ in s.private)
    assert not s.db.query(ContractDB).filter_by(wrestler_id=look(on_air)["winner"]).count()


def test_real_days_move_it_on(on_air):
    for _ in range(7):
        WorldTicker(on_air.small.db, "w").tick()
    assert look(on_air)["week"] == 2


def test_a_poor_promotion_cannot_start(small_api):
    small_api.small.fed("poor", is_npc=False, budget=5000)
    small_api.player("p", fed="poor")
    assert "in the bank" in small_api.as_user("p").post("/federations/poor/contest", {}, 409)["message"]
