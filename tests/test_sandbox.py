"""The sandbox switch: change your own world by hand, and give up its trophies."""

import pytest

from game_service import achievement_service, season_service
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, SeasonChallengeDB, WrestlerStatsDB

URL = "/worlds/w/sandbox"


@pytest.fixture
def mine(small_api):
    s = small_api.small
    s.world.host_user_id, s.world.is_multiplayer, s.world.max_players = "r", False, 1
    s.fed("red", is_npc=False, budget=100)
    s.fed("blue")
    s.wrestler("ana", "blue", ends="2026-09-01")
    small_api.player("r", fed="red")
    s.db.commit()
    return small_api.as_user("r")


def test_nothing_changes_until_it_is_on_and_it_stays_on(mine):
    assert mine.get(URL)["since"] is None
    assert mine.client.patch(f"/game{URL}/promotions/red", json={"budget": 5}).status_code == 409
    assert mine.post(URL)["since"] == "2026-03-02"
    mine.post(URL, status=409)


def test_money_skills_injuries_and_contracts(mine):
    db = mine.small.db
    mine.post(URL)

    def patch(path, body, status=200):
        return mine._read(mine.client.patch(f"/game{URL}{path}", json=body), status)
    patch("/promotions/blue", {"budget": 9_000_000, "prestige": 90})
    blue = db.get(GameFederationDB, "blue")
    assert (blue.budget, blue.prestige) == (9_000_000, 90)
    page = patch("/wrestlers/ana", {"popularity": 99, "stats": {"power": 88}, "injured_weeks": 6, "contract_ends": "2027-01-01"})
    row = page["wrestlers"][0]
    assert (row["popularity"], row["stats"]["power"], row["injured"], row["contract_ends"]) == (99, 88, True, "2027-01-01")
    assert db.get(GameWrestlerDB, "ana").morale == 60 and db.query(WrestlerStatsDB).filter_by(wrestler_id="ana").one().speed == 50
    patch("/wrestlers/ana", {"injured_weeks": 0})
    assert not db.get(GameWrestlerDB, "ana").is_injured and db.query(ContractDB).filter_by(wrestler_id="ana").one().end_date == "2027-01-01"
    for body in ({"contract_ends": "2020-01-01"}, {"stats": {"luck": 5}}, {"stats": {"power": 500}}):
        patch("/wrestlers/ana", body, 409)
    patch("/wrestlers/ana", {"popularity": 101}, 422)
    patch("/wrestlers/nobody", {}, 404)


def test_not_with_other_people_or_halfway_through_a_scenario(mine):
    s = mine.small
    s.world.world_config = {"scenario": {"status": "active"}}
    s.db.commit()
    assert "scenario" in mine.post(URL, status=409)["message"]
    s.world.world_config, s.world.is_multiplayer = {}, True
    s.db.commit()
    assert "Other people" in mine.post(URL, status=409)["message"]
    mine.as_user("stranger").get(URL, 403)


def test_a_sandbox_has_no_trophies(mine):
    s = mine.small
    red = s.db.get(GameFederationDB, "red")
    assert achievement_service.achievements(s.db, red, "2026-03-02")["has_achievements"]
    key = next(iter(season_service.CHALLENGES))
    s.add(SeasonChallengeDB(world_id="w", federation_id="red", year=2026, key=key, target=0, progress=0, status="active", picked_date="2026-01-01"))
    mine.post(URL)
    assert not achievement_service.achievements(s.db, red, "2026-03-02")["has_achievements"]
    assert season_service.check_challenges(s.db, s.world, "2026-03-03") == []
