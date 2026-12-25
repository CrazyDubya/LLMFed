"""What one promoter in a shared world can't learn about, or do to, another's promotion."""

import re

import pytest

from models.game_models import (
    BotSeatDB, ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, PlayerDB, WorldDB,
)
from tests.test_route_protection import OWNER, OWNER_ORDER, SPECTATOR_READS, _call, world  # noqa: F401

# Reads that answer any player in the world: the world's own pages, or the caller's own promotion.
SHARED_PAGES = re.compile(
    r"/game/worlds/\{world_id\}(/.*)?|/game/snapshots(/tape|/compare)?|/game/wrestlers/\{wrestler_id\}/(follow|page)"
    r"|/game/federations/\{federation_id\}/(identity|rankings|tag-rankings|referees)")


@pytest.fixture(scope="module")
def rival(world):  # noqa: F811
    """The bot seat the route sweep adds: a second promoter in the owner's world."""
    with world.sessions.begin() as db:
        db.get(WorldDB, world.ids["world_id"]).is_multiplayer = True
        return db.query(BotSeatDB).filter_by(world_id=world.ids["world_id"]).first().user_id


READS = [r for r in OWNER_ORDER if r[0] == "GET" and r not in SPECTATOR_READS and not SHARED_PAGES.fullmatch(r[1])]


@pytest.mark.parametrize("method,path", READS, ids=[p for _, p in READS])
def test_a_rivals_private_pages_stay_shut(world, rival, method, path):  # noqa: F811
    assert _call(world, rival, method, path).status_code in (403, 404)


# Moves on something that belongs to one promotion: another promoter's id must be refused.
OWNED = re.compile(r"/game/(federations/\{federation_id\}|shows/\{show_id\}|intents|renewals|deals|incidents|stables"
                   r"|storylines|vignettes|manager-bonds)/.*|/worlds/\{world_id\}/federations/.*"
                   r"|/game/worlds/\{world_id\}/federations/.*|/game/(stables|storylines|vignettes)/\{\w+\}")
WRITES = [r for r in OWNER_ORDER if r[0] != "GET" and OWNED.fullmatch(r[1])]


@pytest.mark.parametrize("method,path", WRITES, ids=[f"{m} {p}" for m, p in WRITES])
def test_a_rival_cant_touch_what_isnt_theirs(world, rival, method, path):  # noqa: F811
    assert _call(world, rival, method, path).status_code in (403, 404)


def test_a_planned_finish_is_the_bookers_secret(world, rival):  # noqa: F811
    ids = world.ids
    a, b = ids["wrestlers"][2:4]
    show = world.ok(world.as_user(OWNER).post(f"/game/federations/{ids['federation_id']}/shows",
                                              json={"name": "Secret Finish", "game_date": ids["later"]}), 201)
    world.ok(world.as_user(OWNER).post(f"/game/shows/{show['id']}/matches", json={
        "participant_ids": [a, b], "planned_winner_id": b}), 201)
    # The card names the match to everyone; the finish stays with the booker.
    card = world.ok(world.as_user(rival).get(f"/game/shows/{show['id']}/card"))
    match_id = card["segments"][0]["match_id"]
    assert world.ok(world.as_user(OWNER).get(f"/game/matches/{match_id}"))["winner_id"] == b
    seen = world.ok(world.as_user(rival).get(f"/game/matches/{match_id}"))
    assert seen["winner_id"] is None and seen["finish_type"] is None
    with world.sessions.begin() as db:
        db.get(MatchDB, match_id).is_completed = True
    assert world.ok(world.as_user(rival).get(f"/game/matches/{match_id}"))["winner_id"] == b


def test_an_owners_verdict_stays_with_its_promotion(world, rival):  # noqa: F811
    ids = world.ids
    with world.sessions.begin() as db:
        name = db.get(GameFederationDB, ids["federation_id"]).name
        db.add(GameNarrativeLogDB(world_id=ids["world_id"], game_date=ids["today"], tick=1,
                                  event_type="owner_targets", description=f"{name}: The board is unhappy.",
                                  importance=7, involved_entities=[ids["federation_id"]]))
    url = f"/game/worlds/{ids['world_id']}/narrative"
    assert "The board is unhappy." in world.as_user(OWNER).get(url).text
    assert "The board is unhappy." not in world.as_user(rival).get(url).text


def test_promos_are_for_your_own_wrestlers_once_a_day(world, rival):  # noqa: F811
    ids = world.ids
    url = f"/game/worlds/{ids['world_id']}/promos"
    theirs = ids["wrestlers"][3]
    with world.sessions() as db:
        before = db.get(GameWrestlerDB, theirs).popularity
    assert world.as_user(rival).post(url, json={"wrestler_id": theirs}).status_code == 403
    with world.sessions() as db:
        assert db.get(GameWrestlerDB, theirs).popularity == before
        assert db.query(PlayerDB).filter_by(user_id=rival).one().federation_id != ids["federation_id"]
        assert db.query(ContractDB).filter_by(wrestler_id=theirs, status="active").one().federation_id \
            == ids["federation_id"]
    assert world.as_user(OWNER).post(url, json={"wrestler_id": theirs}).status_code == 201
    again = world.as_user(OWNER).post(url, json={"wrestler_id": theirs, "player_content": "One more thing."})
    assert again.status_code == 409
