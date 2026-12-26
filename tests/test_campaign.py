"""The campaign: five scenarios in a row, with your name and your people coming along."""

import pytest

from game_service import campaign_service as campaign, scenario_service, world_notes
from game_service.world_service import create_new_game
from game_service.world_ticker import WorldTicker
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB, WrestlerStatsDB


@pytest.fixture
def first(small_api):
    db = small_api.small.db
    db.commit()
    player = create_new_game(db, "me", {"name": "Start", "scenario": "campaign", "world_config": {"seed": 5}},
                             {"player_type": "promoter", "federation_name": "Little Big Time"})
    return small_api, db, db.get(WorldDB, player.world_id), db.get(GameFederationDB, player.federation_id)


def finish(db, world, won=True):
    state = dict(world.world_config["scenario"])
    state.update(status="won" if won else "lost", result="Done.")
    world.world_config = {**world.world_config, "scenario": state}
    db.commit()


def sign(db, world, fed, *names, morale=90, popularity=80):
    pool = db.query(GameWrestlerDB).filter_by(world_id=world.id).order_by(GameWrestlerDB.name).all()
    for name, wrestler in zip(names, pool):
        db.query(ContractDB).filter_by(wrestler_id=wrestler.id).delete()
        wrestler.name, wrestler.morale, wrestler.popularity = name, morale, popularity
        db.add(ContractDB(world_id=world.id, wrestler_id=wrestler.id, federation_id=fed.id, salary_weekly=900,
                          start_date=world.current_game_date, end_date="2030-01-01"))
    db.commit()
    return pool[:len(names)]


def test_the_campaign_is_on_the_scenario_list_and_opens_at_chapter_one(first):
    api, db, world, fed = first
    api.as_user("me")
    entry = [s for s in api.get("/scenarios") if s["id"] == "campaign"][0]
    assert entry["chapters"] == 5
    now = api.get(f"/worlds/{world.id}/campaign")["campaign"]
    assert (now["chapter"], now["status"], now["next"], now["can_continue"]) == (1, "active", None, False)
    assert (fed.budget, fed.prestige) == (15000, 10)
    assert "first" in api.post(f"/worlds/{world.id}/campaign/next", {}, 409)["message"]


def test_reputation_and_the_people_you_pick_come_along(first):
    api, db, world, fed = first
    ana, bo, cy = sign(db, world, fed, "Ana Loyal", "Bo Loyal", "Cy Sour")
    cy.morale, fed.prestige, fed.budget = 20, 40, 90_000
    stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=ana.id).one()
    stats.charisma = 93
    finish(db, world)
    api.as_user("me")
    now = api.get(f"/worlds/{world.id}/campaign")["campaign"]
    assert {f["name"] for f in now["followers"]} == {"Ana Loyal", "Bo Loyal"} and now["next"]["chapter"] == 2
    assert "willing" in api.post(f"/worlds/{world.id}/campaign/next", {"wrestler_ids": [cy.id]}, 409)["message"]
    player = api.post(f"/worlds/{world.id}/campaign/next", {"wrestler_ids": [ana.id]}, 201)
    fresh, new_fed = db.get(WorldDB, player["world_id"]), db.get(GameFederationDB, player["federation_id"])
    assert (new_fed.name, new_fed.prestige, new_fed.budget) == ("Little Big Time", 32, 49_000)
    assert fresh.current_game_date == world.current_game_date
    star = db.query(GameWrestlerDB).filter_by(world_id=fresh.id, name="Ana Loyal").one()
    assert star.popularity == 65 and star.id != ana.id
    assert db.query(WrestlerStatsDB).filter_by(wrestler_id=star.id).one().charisma == 93
    assert db.query(ContractDB).filter_by(wrestler_id=star.id, federation_id=new_fed.id, status="active").one().salary_weekly == 900
    assert fresh.world_config["scenario"]["target"] == 75  # never won on day one by who you brought
    old = api.get(f"/worlds/{world.id}/campaign")["campaign"]
    assert old["next_world_id"] == fresh.id and not old["can_continue"]
    api.post(f"/worlds/{world.id}/campaign/next", {}, 409)
    WorldTicker(db, fresh.id).tick()
    assert db.get(WorldDB, fresh.id).world_config["scenario"]["status"] == "active"


def test_a_lost_chapter_starts_again_as_it_was(first):
    api, db, world, fed = first
    sign(db, world, fed, "Ana Loyal")
    fed.prestige = 40
    finish(db, world)
    two = db.get(WorldDB, campaign.go_on(db, world, "me").world_id)
    db.commit()
    finish(db, two, won=False)
    api.as_user("me")
    assert api.get(f"/worlds/{two.id}/campaign")["campaign"]["next"]["retry"]
    again = db.get(WorldDB, api.post(f"/worlds/{two.id}/campaign/next", {}, 201)["world_id"])
    assert again.world_config["campaign"]["chapter"] == 2
    assert [p["status"] for p in again.world_config["campaign"]["past"]] == ["won", "lost"]
    assert db.query(GameWrestlerDB).filter_by(world_id=again.id, name="Ana Loyal").count() == 1
    assert world_notes.load(db, again.id, campaign.PACKED_KEY) and "packed" not in again.world_config["campaign"]


def test_all_five_chapters_and_nobody_starts_at_the_top(first):
    _api, db, world, _fed = first
    for chapter in range(2, 6):
        db.get(GameFederationDB, world.world_config["scenario"]["federation_id"]).prestige = 95
        finish(db, world)
        world = db.get(WorldDB, campaign.go_on(db, world, "me").world_id)
        db.commit()
        assert world.world_config["campaign"]["chapter"] == chapter
        fed = db.get(GameFederationDB, world.world_config["scenario"]["federation_id"])
        assert scenario_service.check(db, world, world.current_game_date) is None, chapter
    assert scenario_service.progress(db, world)["current"] >= 2 and fed.prestige == 76
    finish(db, world)
    assert campaign.view(db, world, "me")["complete"]
    with pytest.raises(ValueError, match="last chapter"):
        campaign.go_on(db, world, "me")


def test_other_worlds_have_no_campaign_and_strangers_no_look(first):
    api, _db, world, _fed = first
    api.player("x", fed=api.small.fed("solo", is_npc=False).id)
    api.as_user("x")
    assert api.get("/worlds/w/campaign")["campaign"] is None
    api.get(f"/worlds/{world.id}/campaign", 404)
