"""Year in motion: each Monday's leaders, kept and played back."""

import pytest

from game_service import motion_service as motion
from game_service.world_ticker import WorldTicker
from models.game_models import GameWrestlerDB


@pytest.fixture
def race(small_api):
    s = small_api.small
    s.fed("red", name="Red", prestige=70, is_npc=False)
    s.fed("blue", name="Blue", prestige=40)
    for wid, pop in (("ana", 80), ("bo", 60), ("cy", 20)):
        s.wrestler(wid, "red", popularity=pop)
    small_api.player("r", fed="red")
    s.db.commit()
    return small_api.as_user("r")


def test_a_week_is_its_leaders_and_two_weeks_are_a_race(race):
    s = race.small
    motion.write_down(s.db, s.world, "2026-03-02")
    s.db.get(GameWrestlerDB, "bo").popularity = 95
    s.db.get(GameWrestlerDB, "cy").is_active = False
    s.db.flush()
    for _ in range(2):  # the same Monday twice is still one week
        motion.write_down(s.db, s.world, "2026-03-09")
    s.db.commit()
    page = race.get("/worlds/w/motion")
    assert (page["year"], page["years"]) == ("2026", ["2026"])
    assert [[i for i, _v in w["people"]] for w in page["weeks"]] == [["ana", "bo", "cy"], ["bo", "ana"]]
    assert page["weeks"][0]["promotions"] == [["red", 70], ["blue", 40]] and page["names"]["cy"] == "Cy"
    race.as_user("stranger").get("/worlds/w/motion", 404)


def test_years_are_kept_apart_and_old_ones_go(race, monkeypatch):
    monkeypatch.setattr(motion, "YEARS", 2)
    s = race.small
    for day in ("2024-12-30", "2025-01-06", "2026-01-05"):
        motion.write_down(s.db, s.world, day)
    s.db.commit()
    assert race.get("/worlds/w/motion")["years"] == ["2026", "2025"]
    assert [w["date"] for w in race.get("/worlds/w/motion?year=2025")["weeks"]] == ["2025-01-06"]
    assert race.get("/worlds/w/motion?year=2020")["weeks"] == []


def test_mondays_write_it_down(race):
    s = race.small
    for _ in range(8):  # from Monday 2 March to Tuesday 10 March
        WorldTicker(s.db, "w").tick()
    assert [w["date"] for w in motion.read(s.db, "w")["weeks"]] == ["2026-03-09"]
