"""The monthly magazine: one issue a month, from what anybody could have seen."""

import pytest

from game_service import magazine_service as magazine, world_notes
from game_service.world_ticker import WorldTicker


@pytest.fixture
def march(small_api):
    s = small_api.small
    s.fed("red", name="Red")
    s.fed("blue", name="Blue")
    for wid, fed, pop in (("ana", "red", 80), ("bo", "red", 60), ("cy", "blue", 70), ("di", "blue", 40)):
        s.wrestler(wid, fed, popularity=pop, alignment="heel" if wid == "ana" else "face")
    s.title("world", "red", holder="ana", since="2026-03-14", name="World Title", prestige=90)
    s.title("tv", "blue", holder="cy", since="2026-03-20", name="TV Title", prestige=30)
    s.show("big", "red", "2026-03-14", name="Big Night", is_completed=True, overall_rating=4.4)
    s.show("dud", "blue", "2026-03-20", name="Rain Delay", is_completed=True, overall_rating=1.5)
    s.match("m1", ["ana"], ["bo"], show="big", match_rating=4.6)
    s.match("m2", ["cy"], ["di"], show="dud", match_rating=1.5)
    s.world.current_game_date = "2026-04-01"
    s.fed("me", is_npc=False)
    small_api.player("p", fed="me")
    s.db.commit()
    return small_api


def issue(api, day="2026-04-01"):
    s = api.small
    out = magazine.tick(s.db, s.world, day)
    s.db.commit()
    return out


def test_the_biggest_new_champion_is_on_the_cover_and_talks_like_themselves(march):
    now = issue(march)
    assert (now["number"], now["cover"]["headline"], now["cover"]["title"]) == (1, "Ana", "World Title")
    assert [r["name"] for r in now["top"]][:2] == ["Ana", "Cy"] and now["top"][0]["federation"] == "Red"
    talk = now["interview"]
    assert talk["name"] == "Ana" and len(talk["asked"]) == 4
    assert talk["asked"][0]["a"] in magazine.ANSWERS["heel"]["champion"] and talk["asked"][2]["a"] == magazine.TOP_HEEL
    letters = " ".join(x["text"] for x in now["letters"])
    assert "Big Night" in letters and "Rain Delay" in letters and len({x["from"] for x in now["letters"]}) == 3
    assert now["month_in_numbers"] == {"shows": 2, "title_changes": 2, "signings": 0}


def test_it_comes_out_once_and_keeps_the_shelf(march):
    issue(march)
    assert issue(march) is None and issue(march, "2026-04-02") is None
    s = march.small
    s.show("april", "blue", "2026-04-10", name="April Show", is_completed=True, overall_rating=3.5)
    s.match("m3", ["di"], ["cy"], show="april", match_rating=4.0)
    second = issue(march, "2026-05-01")
    assert second["number"] == 2 and second["cover"]["headline"] == "Cy vs Di"  # no new champion this month
    assert {r["name"]: r["last"] for r in second["top"]}["Ana"] == 1
    page = march.as_user("p").get("/worlds/w/magazine")
    assert page["months"] == ["2026-04", "2026-03"] and page["issue"]["month"] == "2026-04"
    assert march.get("/worlds/w/magazine?month=2026-03")["issue"]["cover"]["headline"] == "Ana"
    assert march.get("/worlds/w/magazine?month=2020-01")["issue"] is None
    march.as_user("stranger").get("/worlds/w/magazine", 404)


def test_old_issues_make_room_but_the_numbers_go_on(march, monkeypatch):
    monkeypatch.setattr(magazine, "KEPT", 1)
    s = march.small
    world_notes.save(s.db, "w", magazine._key("2026-02"), {"month": "2026-02", "number": 7, "top": []})
    assert issue(march)["number"] == 8 and magazine.issues(s.db, "w") == ["2026-03"]


def test_a_player_is_never_interviewed(march):
    s = march.small
    for wid in ("ana", "bo", "cy", "di"):
        march.player(f"u{wid}", wrestler=wid)
        s.db.get(magazine.GameWrestlerDB, wid).is_npc = False
    s.db.commit()
    assert issue(march)["interview"] is None


def test_a_quiet_month_has_no_issue_and_a_real_first_does(march):
    s = march.small
    assert magazine.tick(s.db, s.world, "2026-08-01") is None
    s.world.current_game_date = "2026-03-31"
    s.db.commit()
    WorldTicker(s.db, "w").tick()
    assert magazine.issues(s.db, "w") == ["2026-03"]
