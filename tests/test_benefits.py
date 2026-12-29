"""Benefit shows: the gate goes away, and the people come back."""

import pytest

from game_service import benefit_service as benefits, fan_service
from game_service.show_simulation_service import simulate_show
from models.game_models import GameFederationDB, GameWrestlerDB, ShowDB, WrestlerStatsDB


@pytest.fixture
def town(small_api):
    s = small_api.small
    fed = s.fed("red", is_npc=False)
    fed.fan_base_snapshot = fan_service.fan_base_to_json(fan_service.create_initial_fan_base("red", federation_size="small"))
    for wid in ("ana", "bo", "cy", "hurt"):
        s.wrestler(wid, "red", morale=50, stats={"loyalty": 50})
    s.db.get(GameWrestlerDB, "hurt").is_injured = True
    s.db.get(GameWrestlerDB, "hurt").injury_return_date = "2026-09-01"
    small_api.player("r", fed="red")
    s.show("tv", "red", "2026-03-06")
    s.match("m", ["ana"], ["bo"], show="tv", is_completed=False, match_rating=None)
    s.db.commit()
    return small_api.as_user("r")


def loyalty(db):
    base = db.get(GameFederationDB, "red").fan_base_snapshot["segments"]
    return sum(seg["loyalty"] for seg in base.values()) / len(base)


def run(api, sid="tv"):
    s = api.small
    show = s.db.get(ShowDB, sid)
    s.world.current_game_date = show.game_date
    out = simulate_show(s.db, show, s.world, s.log)
    s.db.commit()
    return show, out["events"]


def test_a_night_for_somebody_who_is_hurt(town):
    db = town.small.db
    page = town.get("/shows/tv/benefit")
    assert [w["id"] for w in page["hurt"]] == ["hurt"] and page["possible"]
    assert town.put("/shows/tv/benefit", {"wrestler_id": "hurt"})["benefit"] == {"for": "Hurt", "given": None}
    before = db.get(GameFederationDB, "red").weekly_revenue
    show, events = run(town)
    assert show.gate_revenue > 0 and any(f"raised ${show.gate_revenue:,.0f} for Hurt" in e for e in events)
    assert town.get("/shows/tv/benefit")["benefit"]["given"] == round(show.gate_revenue, 2)
    assert db.get(GameWrestlerDB, "hurt").morale == 65 and db.get(GameWrestlerDB, "cy").morale == 51
    stats = {s.wrestler_id: s.loyalty for s in db.query(WrestlerStatsDB)}
    assert stats == {"ana": 52, "bo": 52, "cy": 50, "hurt": 60}
    fed = db.get(GameFederationDB, "red")
    assert benefits.on_show(db, show, fed, town.small.log) == [] and before is not None


def test_the_gate_is_really_gone_and_a_cause_moves_the_fans(town):
    db, s = town.small.db, town.small
    s.show("next", "red", "2026-03-13")
    show, fed = db.get(ShowDB, "next"), db.get(GameFederationDB, "red")
    show.gate_revenue, show.attendance, show.capacity = 40_000, 5000, 5000
    town.put("/shows/next/benefit", {"cause": "gym"})
    money, fans = fed.weekly_revenue or 0, loyalty(db)
    benefits.on_show(db, show, fed, s.log)
    assert fed.weekly_revenue == money - 40_000 and loyalty(db) == pytest.approx(fans + 3, abs=0.05)


def test_one_every_three_months_and_not_on_a_big_night(town):
    s = town.small
    for sid, day, kind in (("soon", "2026-04-10", "weekly"), ("later", "2026-06-12", "weekly"), ("big", "2026-09-20", "ppv")):
        s.show(sid, "red", day, show_type=kind)
    s.db.commit()
    town.put("/shows/tv/benefit", {"cause": "gym"})
    assert "2026-06-05" in town.put("/shows/soon/benefit", {"cause": "gym"}, 409)["message"]
    town.put("/shows/later/benefit", {"cause": "children"})
    town.put("/shows/big/benefit", {"cause": "gym"}, 409)
    town.delete("/shows/tv/benefit")
    town.delete("/shows/tv/benefit", 409)
    assert town.get("/shows/tv/benefit")["benefit"] is None


def test_it_has_to_be_for_somebody_real(town):
    for body in ({}, {"wrestler_id": "ana"}, {"cause": "me"}, {"wrestler_id": "hurt", "cause": "gym"}):
        town.put("/shows/tv/benefit", body, 409)
    town.as_user("stranger").get("/shows/tv/benefit", 403)
