"""Road agents: the retired and the veterans, laying out matches."""

import random

import pytest

from game_service import road_agent_service as agents
from game_service.show_simulation_service import simulate_show
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, ShowDB

READER = {"psychology": 80, "technical": 90, "submission": 70, "aerial": 30, "power": 40, "charisma": 30, "mic_skill": 30, "selling": 40}


@pytest.fixture
def office(small_api):
    s = small_api.small
    s.fed("red", is_npc=False, budget=100_000)
    s.fed("blue", is_npc=False)
    for user, fed in (("r", "red"), ("b", "blue")):
        small_api.player(user, fed=fed)
    s.wrestler("legend", stats=READER, is_active=False, retirement_date="2020-01-01", experience_years=25)
    s.wrestler("vet", "red", stats={**READER, "technical": 40, "submission": 30, "brawling": 88}, experience_years=18)
    s.wrestler("green", "red", stats=READER, experience_years=2)
    s.wrestler("dull", stats={"psychology": 20}, is_active=False, retirement_date="2020-01-01")
    for wid in ("ana", "bo"):
        s.wrestler(wid, "red", stats={"technical": 75, "aerial": 20})
    s.show("tv", "red", "2026-03-06")
    s.match("m", ["ana"], ["bo"], show="tv", is_completed=False, match_rating=None)
    s.match("n", ["vet"], ["bo"], show="tv", position=2, is_completed=False, match_rating=None, stipulation="No DQ")
    s.db.commit()
    return small_api.as_user("r")


URL = "/federations/red/road-agents"


def test_the_retired_and_your_own_veterans_would_do_it(office):
    page = office.get(URL)
    assert {(c["id"], c["speciality"], c["worth"]) for c in page["candidates"]} == {("legend", "technical", 0.28), ("vet", "rough", 0.28)}
    assert [c["id"] for c in office.as_user("b").get("/federations/blue/road-agents")["candidates"]] == ["legend"]
    office.get(URL, 403)


def test_one_job_each_and_three_at_most(office):
    office.post(URL, {"wrestler_id": "legend"}, 201)
    office.post(URL, {"wrestler_id": "green"}, 409)
    assert "somebody else" in office.as_user("b").post("/federations/blue/road-agents", {"wrestler_id": "legend"}, 409)["message"]
    office.as_user("r").delete(f"{URL}/legend")
    office.delete(f"{URL}/legend", 409)
    assert office.as_user("b").post("/federations/blue/road-agents", {"wrestler_id": "legend"}, 201)["agents"][0]["retired"]


def test_they_take_two_matches_and_never_their_own(office):
    s = office.small
    for wid in ("legend", "vet"):
        office.post(URL, {"wrestler_id": wid}, 201)
    s.match("o", ["ana"], ["green"], show="tv", position=3, is_completed=False)
    s.db.commit()
    assert "match they're in" in office.put("/shows/tv/matches/n/road-agent", {"wrestler_id": "vet"}, 409)["message"]
    for mid in ("m", "n"):
        page = office.put(f"/shows/tv/matches/{mid}/road-agent", {"wrestler_id": "legend"})
    assert [m["agent_id"] for m in page["matches"]] == ["legend", "legend", None]
    assert {m["match_id"]: m["suited"] for m in page["matches"]} == {"m": ["legend"], "n": ["vet"], "o": ["legend"]}
    assert "2 matches a night" in office.put("/shows/tv/matches/o/road-agent", {"wrestler_id": "legend"}, 409)["message"]
    office.put("/shows/tv/matches/n/road-agent", {})
    office.put("/shows/tv/matches/o/road-agent", {"wrestler_id": "legend"})


def test_their_kind_of_match_gains_most(office):
    s = office.small
    office.post(URL, {"wrestler_id": "legend"}, 201)
    for mid in ("m", "n"):
        office.put(f"/shows/tv/matches/{mid}/road-agent", {"wrestler_id": "legend"})
    show, m, n = s.db.get(ShowDB, "tv"), s.db.get(MatchDB, "m"), s.db.get(MatchDB, "n")
    assert agents.lay_out(s.db, show, m, 3.0) == (3.28, "Legend laid this one out, and it was their kind of match.")
    assert agents.lay_out(s.db, show, n, 3.0)[0] == 3.09
    assert agents.lay_out(s.db, show, m, 4.9)[0] == 5.0
    office.delete(f"{URL}/legend")
    assert agents.lay_out(s.db, show, m, 3.0) == (3.0, None)


def test_on_the_night_it_is_on_the_match(office):
    s = office.small
    office.post(URL, {"wrestler_id": "legend"}, 201)
    office.put("/shows/tv/matches/m/road-agent", {"wrestler_id": "legend"})
    random.seed(2)
    s.world.current_game_date = "2026-03-06"
    simulate_show(s.db, s.db.get(ShowDB, "tv"), s.world, s.log)
    note = s.db.get(MatchDB, "m").notes["road_agent"]
    assert note["name"] == "Legend" and note["suited"] and note["added"] > 0
    assert "road_agent" not in (s.db.get(MatchDB, "n").notes or {})


def test_wages_and_a_veteran_who_leaves(office):
    s = office.small
    for wid in ("legend", "vet"):
        office.post(URL, {"wrestler_id": wid}, 201)
    before = s.db.get(GameFederationDB, "red").budget
    agents.pay(s.db, s.world)
    assert s.db.get(GameFederationDB, "red").budget == before - 1200
    s.db.query(ContractDB).filter_by(wrestler_id="vet").one().status = "expired"
    s.db.commit()
    agents.pay(s.db, s.world)
    s.db.commit()
    assert s.db.get(GameFederationDB, "red").budget == before - 1800
    assert [a["id"] for a in office.get(URL)["agents"]] == ["legend"]
    s.db.get(GameWrestlerDB, "vet").is_active = False
    WorldTicker(s.db, "w").tick()
