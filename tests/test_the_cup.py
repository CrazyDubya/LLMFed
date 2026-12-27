"""The Cup: every promotion sends two men and two women, and a different one hosts each year."""

import pytest

from game_service import cup_service as cup
from game_service import live_show_service, show_simulation_service
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldNewsDB,
)


@pytest.fixture
def three(small_api):
    small = small_api.small
    small.world.current_game_date = "2026-08-15"
    for n, fid in enumerate(("raw", "nxt", "ecw")):
        small.fed(fid, is_npc=fid != "raw", prestige=50 + n)
        for g, gender in (("m", "male"), ("w", "female")):
            for i in range(3):
                small.wrestler(f"{fid}-{g}{i}", fid, gender=gender, popularity=70 - 10 * i + n)
    small_api.player("me", fed="raw")
    small.db.commit()
    return small


def _day(small, day):
    small.world.current_game_date = day
    out = cup.tick(small.db, small.world, day, small.log, small.tell)
    small.db.commit()
    return out


def _play(small, until="2026-11-30"):
    """Run each night on its date and let the Cup plan the next."""
    while cup.state(small.db, "w")["stage"] == "running":
        night = small.db.get(ShowDB, cup.state(small.db, "w")["nights"][-1])
        assert night.game_date <= until
        small.world.current_game_date = night.game_date
        for pid in small.db.query(GameWrestlerDB):
            pid.condition, pid.is_injured = 100, False
        show_simulation_service.simulate_show(small.db, night, small.world, live_show_service.narrative_logger(small.db, small.world))
        small.db.flush()
        _day(small, night.game_date)


def test_a_whole_cup(small_api, three):
    _day(three, "2026-08-15")
    saved = cup.state(three.db, "w")
    assert saved["host_id"] == "ecw"      # nobody has hosted, so the most prestigious goes first
    assert "Pick your two men" in three.private[-1][0]
    _day(three, "2026-08-31")
    view = small_api.as_user("me").get("/federations/raw/cup")
    assert view["stage"] == "running" and view["host"] == "ECW" and len(view["brackets"]) == 2
    assert view["nights"] == [{"show_id": view["nights"][0]["show_id"], "name": "The Cup 2026: Night 1",
                               "date": "2026-09-05", "done": False}]
    for bracket in view["brackets"]:
        for bout in bracket["rounds"][0]["bouts"]:
            if bout["a"] and bout["b"]:
                assert bout["a"]["federation"] != bout["b"]["federation"]
    _play(three)
    view = small_api.get("/federations/raw/cup")
    assert view["stage"] == "over" and view["past"][0]["host"] == "ECW"
    winner = view["past"][0]["winners"]["men"]
    assert winner["name"].endswith(("M0", "M1")) and view["brackets"][0]["winner"]["name"] == winner["name"]
    assert three.db.query(WorldNewsDB).filter(WorldNewsDB.headline.contains("wins The Cup 2026")).count() == 2
    assert three.db.get(GameFederationDB, "ecw").prestige >= 53
    assert _day(three, "2026-10-30") == []


def test_you_pick_your_own_entrants_until_the_draw(small_api, three):
    url = "/federations/raw/cup"
    small_api.as_user("me").put(url, {"gender": "male", "wrestler_ids": ["raw-m2"]}, 409)   # not open yet
    _day(three, "2026-08-15")
    entries = small_api.get(url)["entries"]
    assert entries[0]["chosen"] == ["raw-m0", "raw-m1"]
    entries = small_api.put(url, {"gender": "male", "wrestler_ids": ["raw-m2"]})["entries"]
    assert entries[0]["chosen"] == ["raw-m2", "raw-m0"] and entries[1]["chosen"] == ["raw-w0", "raw-w1"]
    for bad in (["nxt-m0"], ["raw-w0"]):
        small_api.put(url, {"gender": "male", "wrestler_ids": bad}, 409)
    three.db.get(GameWrestlerDB, "raw-m0").is_injured = True
    three.db.flush()
    _day(three, "2026-08-31")
    homes = cup.state(three.db, "w")["homes"]
    assert {w for w in homes if w.startswith("raw-m")} == {"raw-m2", "raw-m1"}   # the hurt one is replaced
    small_api.put(url, {"gender": "male", "wrestler_ids": ["raw-m1"]}, 409)


def test_the_host_changes_every_year(three):
    hosts = []
    for year in range(2026, 2030):
        _day(three, f"{year}-08-15")
        saved = cup.state(three.db, "w")
        hosts.append(saved["host_id"])
        cup._save(three.db, "w", {**saved, "past": [*saved["past"], {"year": year, "host_id": saved["host_id"],
                                                                      "host": "x", "winners": {}}], "stage": "over"})
    assert sorted(hosts[:3]) == ["ecw", "nxt", "raw"] and hosts[3] == hosts[0]


def test_a_night_that_is_called_off_is_held_the_next_week(three):
    _day(three, "2026-08-15")
    _day(three, "2026-08-31")
    night = three.db.get(ShowDB, cup.state(three.db, "w")["nights"][0])
    show_simulation_service._cancel_show(three.db, night, three.log, "storm", [])
    for seg in three.db.query(ShowSegmentDB).filter_by(show_id=night.id):
        from game_service import promoter_tournament_service as tournaments
        tournaments.remove_bout_booking(three.db, night, seg.match_id)
    three.db.commit()
    _day(three, "2026-09-05")
    nights = cup.state(three.db, "w")["nights"]
    again = three.db.get(ShowDB, nights[-1])
    assert len(nights) == 2 and again.game_date == "2026-09-12"
    assert three.db.query(MatchParticipantDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id
                                                   ).filter(ShowSegmentDB.show_id == again.id).count() >= 4


def test_one_promotion_is_not_enough(small):
    small.fed("raw")
    for i in range(4):
        small.wrestler(f"a{i}", "raw", gender="male")
    assert cup.tick(small.db, small.world, "2026-08-15", small.log, small.tell) == []
    assert cup.tick(small.db, small.world, "2026-08-31", small.log, small.tell) == []
