"""Choose your ring: each suits some and gets in the way of others."""

import random

import pytest

from core_engine import match_engine
from game_service import ring_service as rings
from game_service.show_simulation_service import simulate_show
from models.game_models import GameFederationDB, ShowDB

FLYER = {"aerial": 90, "speed": 80, "power": 30, "brawling": 30}
BRUTE = {"aerial": 20, "speed": 30, "power": 90, "brawling": 90}


@pytest.fixture
def gym(small_api):
    s = small_api.small
    s.fed("red", is_npc=False, budget=50_000)
    s.wrestler("flyer", "red", stats=FLYER)
    s.wrestler("brute", "red", stats=BRUTE)
    small_api.player("r", fed="red")
    s.db.commit()
    return small_api.as_user("r")


def test_it_says_who_each_ring_suits(gym):
    page = gym.get("/federations/red/ring")
    said = {r["id"]: (r["helps"], r["hurts"]) for r in page["rings"]}
    assert page["ring"] == "standard" and said["standard"] == ([], [])
    assert said["small"] == (["Brute"], ["Flyer"]) and said["six_sided"] == (["Flyer"], ["Brute"])
    gym.as_user("stranger").get("/federations/red/ring", 403)


def test_changing_it_costs_and_then_you_wait(gym):
    s = gym.small
    assert gym.put("/federations/red/ring", {"ring": "small"})["ring"] == "small"
    assert s.db.get(GameFederationDB, "red").budget == 40_000
    assert "2026-06-01" in gym.put("/federations/red/ring", {"ring": "big"}, 409)["message"]
    s.world.current_game_date = "2026-06-01"
    s.db.commit()
    gym.put("/federations/red/ring", {"ring": "small"}, 409)
    gym.put("/federations/red/ring", {"ring": "round"}, 409)
    assert gym.put("/federations/red/ring", {"ring": "big"})["again"] == "2026-08-31"


def test_it_changes_what_they_can_do_on_the_night(gym, monkeypatch):
    s = gym.small
    seen = []
    real = match_engine.MatchSimulator.simulate
    monkeypatch.setattr(match_engine.MatchSimulator, "simulate",
                        lambda self, people: seen.append({p.wrestler_id: dict(p.stats) for p in people}) or real(self, people))
    for sid in ("one", "two"):
        if sid == "two":
            gym.put("/federations/red/ring", {"ring": "small"})
        s.show(sid, "red")
        s.match(f"m-{sid}", ["flyer"], ["brute"], show=sid, is_completed=False)
        s.db.commit()
        random.seed(1)
        simulate_show(s.db, s.db.get(ShowDB, sid), s.world, s.log)
        for w in ("flyer", "brute"):
            s.db.get(rings.GameWrestlerDB, w).condition = 100
    before, after = seen
    assert after["brute"]["power"] > before["brute"]["power"] and after["flyer"]["aerial"] < before["flyer"]["aerial"]
    assert after["flyer"]["technical"] == before["flyer"]["technical"]
