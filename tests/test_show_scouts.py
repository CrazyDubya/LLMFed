"""Scout a rival's show: someone in the crowd, and what they bring home."""

import pytest

from game_service import show_scout_service as scouts
from game_service.world_ticker import WorldTicker
from models.game_models import GameFederationDB, GameWrestlerDB, RivalStandingDB, ShowDB

FRIDAY = "2026-03-06"


@pytest.fixture
def desk(small_api):
    s = small_api.small
    s.fed("ours", is_npc=False)
    s.fed("apex", name="Apex")
    s.wrestler("brain", "ours", popularity=0, stats={"psychology": 100})
    s.wrestler("star", "ours", popularity=100, stats={"psychology": 10})
    s.wrestler("tired", "apex", condition=20, morale=80)
    s.wrestler("sad", "apex", morale=10)
    s.wrestler("leaving", "apex", ends="2026-04-30")
    s.wrestler("hurt", "apex", is_injured=True)
    s.show("riot", "apex", FRIDAY)
    s.show("far", "apex", "2026-05-01")
    small_api.player("boss", fed="ours")
    small_api.player("other")
    s.db.commit()
    return small_api.as_user("boss")


def run_show(desk, monkeypatch=None, **config):
    s = desk.small
    s.match("m", ["tired"], ["sad"], show="riot", match_rating=4.2)
    s.db.get(ShowDB, "riot").is_completed = True
    s.world.current_game_date = FRIDAY
    s.db.commit()
    scouts.tick(s.db, s.world, FRIDAY, s.tell)
    s.db.commit()


def test_a_sharp_nobody_brings_back_the_lot(desk, monkeypatch):
    page = desk.get("/federations/ours/show-scouts")
    assert [x["show_id"] for x in page["shows"]] == ["riot"]
    assert [(p["name"], p["hears"], p["spotted"]) for p in page["people"]] == [("Brain", 85, 5), ("Star", 40, 55)]
    page = desk.post("/federations/ours/show-scouts", {"show_id": "riot", "wrestler_id": "brain"})
    assert page["out"]["who"] == "Brain" and desk.small.db.get(GameFederationDB, "ours").budget == 499_000
    monkeypatch.setattr(scouts, "_ear", lambda stats: 100)
    monkeypatch.setattr(scouts, "_spot_chance", lambda w: 0)
    run_show(desk)
    report = desk.get("/federations/ours/show-scouts")["reports"][0]
    text = " ".join(report["lines"])
    assert "Dead on their feet: Tired" in text and "On the shelf: Hurt" in text and "Leaving's deal runs out in April" in text
    assert "Sad was complaining" in text and "Sad and Tired on the way out" in text
    assert {(n["name"], n["why"]) for n in report["names"]} == {("Sad", "unhappy"), ("Leaving", "deal ending")}
    assert desk.small.private[-1][1] == {"federation_ids": ["ours"]}


def test_being_spotted_sours_the_rival(desk, monkeypatch):
    desk.post("/federations/ours/show-scouts", {"show_id": "riot", "wrestler_id": "star"})
    monkeypatch.setattr(scouts, "_spot_chance", lambda w: 100)
    run_show(desk)
    report = desk.get("/federations/ours/show-scouts")["reports"][0]
    assert report["status"] == "spotted" and "recognised" in report["lines"][-1]
    standing = desk.small.db.query(RivalStandingDB).one()
    assert standing.regard == scouts.SPOTTED_REGARD and "spy" in standing.grudges[-1]["reason"]


def test_who_can_go_and_where(desk):
    s = desk.small
    s.show("ours-that-night", "ours", FRIDAY)
    s.match("busy", [], ["brain", "star"], show="ours-that-night", is_completed=False)
    s.db.commit()
    assert "working that night" in desk.post("/federations/ours/show-scouts", {"show_id": "riot", "wrestler_id": "brain"}, 409)["message"]
    assert "next two weeks" in desk.post("/federations/ours/show-scouts", {"show_id": "far", "wrestler_id": "brain"}, 409)["message"]
    assert "your own roster" in desk.post("/federations/ours/show-scouts", {"show_id": "riot", "wrestler_id": "sad"}, 409)["message"]
    desk.as_user("other").get("/federations/ours/show-scouts", 403)


def test_the_day_after_a_show_that_never_ran(desk):
    desk.post("/federations/ours/show-scouts", {"show_id": "riot", "wrestler_id": "brain"})
    for _ in range(5):
        WorldTicker(desk.small.db, "w").tick()
    page = desk.get("/federations/ours/show-scouts")
    assert page["out"] is None and page["reports"][0]["status"] in ("nothing", "back", "spotted")
    assert desk.small.db.get(GameWrestlerDB, "brain").is_active
