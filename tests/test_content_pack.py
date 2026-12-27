"""Content packs: a world made with one uses its names, places and people, and one without is untouched."""

import json
import random
import re

import pytest

from core_engine.crowd import home_region
from game_service import business_office, celebrity_service, content_pack_service, name_pool, world_service
from game_service.world_service import create_world
from models.game_models import GameFederationDB, GameWrestlerDB, WorldDB

FIRST = [f"First{c}" for c in "abcdefghij"]
PACK = {
    "title": "Fog Coast", "something_else": {"ignored": True},
    "names": {"male": [f"{f} M" for f in FIRST], "female": [f"{f} F" for f in FIRST], "surnames": [f"Last{c}" for c in "klmnopqrst"]},
    "towns": ["Gravel Point, OH", "Marsh Harbor, Bahamas", "Tin Creek, TX", "Low Ferry, GA", "Fogmouth, CA"],
    "buildings": [{"name": "Fogmouth Cannery", "town": "Fogmouth, CA", "size": "arena"}],
    "networks": ["Foghorn TV", "Pier 9", "Low Tide Sports"],
    "sponsors": [{"name": "Kelp Flakes", "kind": "family"}, {"name": "Dockside Tools", "kind": "local"}, {"name": "Riptide Cola", "kind": "ratings"}],
    "celebrities": [{"name": "Mo Lantern", "known_for": "lighthouse singer", "fame": 5}, {"name": "Ada Buoy", "known_for": "swimmer", "fame": 3, "athlete": True},
                    {"name": "Gil Net", "known_for": "fishing host", "fame": 1}],
}


@pytest.fixture
def coast(small):
    small.world.world_config = content_pack_service.adopt({**small.world.world_config, "content_pack": PACK})
    small.fed("war", is_npc=False, prestige=70, home_region="West Coast")
    small.db.flush()
    return small


def test_a_world_is_made_from_its_pack(small):
    world = create_world(small.db, "Fog", world_config={"seed": 5, "content_pack": PACK})
    people = small.db.query(GameWrestlerDB).filter_by(world_id=world.id).all()
    assert people and all(re.search(r"First\w [MF] Last\w", w.name) for w in people)
    assert {w.hometown for w in people} <= set(PACK["towns"]) and len({w.hometown for w in people}) > 2
    assert "something_else" not in world.world_config["content_pack"]


def test_a_world_without_one_is_the_same_as_ever(small):
    def names(config):
        world = create_world(small.db, "Plain", world_config={"seed": 9, **config})
        return sorted(w.name for w in small.db.query(GameWrestlerDB).filter_by(world_id=world.id)), world

    plain, world = names({})
    towns_only, _ = names({"content_pack": {"title": "T", "towns": PACK["towns"]}})
    assert plain == towns_only  # towns are given out on their own dice
    assert all(w.hometown is None for w in small.db.query(GameWrestlerDB).filter_by(world_id=world.id))
    assert content_pack_service.of(world) == {}


def test_places_networks_sponsors_and_celebrities(coast):
    world = coast.world
    assert world_service.pick_venue("West Coast", 5000, world) == "Fogmouth Cannery"
    assert world_service.pick_venue("Midwest", 5000, world) in world_service.VENUES["Midwest"]["arena"]
    fed = coast.db.get(GameFederationDB, "war")
    office = business_office.open_talks(coast.db, world, fed)
    assert {b["network"] for b in office.tv_talks["bidders"]} == set(PACK["networks"])
    offer = business_office.offer_sponsor(coast.db, world, fed)
    assert offer["name"] in {s["name"] for s in PACK["sponsors"]} and offer["condition"]
    show = coast.show("tv", "war", day="2026-03-20")
    pool = celebrity_service.options(coast.db, show)["pool"]
    assert [c["name"] for c in pool] == ["Mo Lantern", "Ada Buoy", "Gil Net"]
    row = celebrity_service.book(coast.db, show, pool[1]["key"], "ringside")
    assert celebrity_service.serialize(row)["name"] == "Ada Buoy"


@pytest.mark.parametrize("change,says", [
    ({"title": " "}, "title"), ({"towns": ["Nowhere"] * 5}, "Town, ST"), ({"networks": ["One", "Two"]}, "at least 3 networks"),
    ({"networks": ["A", "a", "B"]}, "are the same"), ({"celebrities": [{"name": "X", "known_for": "Y", "fame": 9}] * 3}, "fame"),
    ({"names": {"male": ["Al"]}}, "at least 10 male names"), ({"sponsors": [{"name": "<b>", "kind": "local"}] * 3}, "Leave out"),
    ({"buildings": [{"name": "Hall", "town": "Fogmouth, CA", "size": "huge"}]}, "size"),
])
def test_a_bad_pack_says_what_is_wrong(change, says):
    with pytest.raises(ValueError, match="can't be used") as e:
        content_pack_service.adopt({"content_pack": {**PACK, **change}})
    assert says in str(e.value)


def test_an_empty_pack_is_refused():
    with pytest.raises(ValueError, match="nothing in it"):
        content_pack_service.adopt({"content_pack": {"title": "Empty"}})


def test_the_setup_page_sends_it(small_api):
    small_api.player("host", fed=small_api.small.fed("war").id)
    small_api.small.db.commit()
    small_api.as_user("host")
    body = {"name": "Mine", "world_config": {"content_pack": PACK}}
    world = small_api.post("/worlds", body, status=201)
    assert world["world_config"]["content_pack"]["title"] == "Fog Coast"
    small_api.post("/worlds", {**body, "world_config": {"content_pack": {"title": "x"}}}, status=400)
    assert small_api.small.db.query(WorldDB).count() == 2


def test_the_starter_file_works():
    text = open("web-ui/src/utils/contentPack.ts", encoding="utf-8").read()
    starter = json.loads(re.search(r"STARTER = `(.*?)`", text, re.S).group(1))
    pack = content_pack_service.adopt({"content_pack": starter["pack"]})["content_pack"]
    assert set(pack) == {"title", "names", "towns", "buildings", "networks", "sponsors", "celebrities"}
    assert all(home_region(t) for t in pack["towns"])


def test_names_run_out_gracefully():
    taken = set()
    rnd = random.Random(3)
    made = [name_pool.pick("male", taken, rnd, PACK["names"]) for _ in range(150)]
    assert len(set(made)) == 150 and all("First" in n for n in made)
