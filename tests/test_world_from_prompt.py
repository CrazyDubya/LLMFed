"""World from a prompt, and scenarios with a goal and a deadline."""

from tests.conftest import make_test_async_engine
import json
import random

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy, scenario_service, world_blueprint
from game_service.world_service import create_new_game, create_world
from models.db_models import Base
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, StorylineDB, UserDB, WorldDB,
)


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    session.add(UserDB(id="host", username="host", email="host@example.test", password_hash="unused"))
    await session.commit()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


# ---------------------------------------------------------------------------
# Reading a premise with the rules
# ---------------------------------------------------------------------------

def test_rules_read_era_and_themes():
    random.seed(3)
    bp = world_blueprint.rules_blueprint("1987 territory days")
    assert bp.start_date == "1987-01-01"
    assert bp.themes == ["territory"]
    assert 4 <= len(bp.federations) <= 6
    assert all(f.style in world_blueprint.STYLES for f in bp.federations)
    assert len({f.name for f in bp.federations}) == len(bp.federations)
    assert len(bp.rivalries) == 2 and bp.wrestlers


@pytest.mark.parametrize("premise,year", [
    ("lucha libre in the 90s", 1995), ("a dying indie", None), ("strong style in 2003", 2003),
    ("cyberpunk neon future", 2077),
])
def test_rules_years(premise, year):
    random.seed(1)
    bp = world_blueprint.rules_blueprint(premise)
    assert bp.start_date == (f"{year}-01-01" if year else "2026-01-01")


def test_rules_are_stable_for_the_same_seed():
    random.seed(9)
    a = world_blueprint.rules_blueprint("strong style japan")
    random.seed(9)
    b = world_blueprint.rules_blueprint("strong style japan")
    assert a == b


def test_indie_is_small_and_poor():
    random.seed(2)
    bp = world_blueprint.rules_blueprint("a dying indie in a small town")
    assert len(bp.federations) <= 3
    assert bp.economy_health < 75 and bp.roster_size <= 32
    assert all(f.prestige <= 40 for f in bp.federations)


# ---------------------------------------------------------------------------
# The LLM's draft
# ---------------------------------------------------------------------------

DRAFT = {
    "year": 1979, "mood": "booming",
    "backstory": "Two families run the city and the arena is sold out every Friday.",
    "federations": [
        {"name": "Harbor City Wrestling", "short_name": "HCW", "region": "Northeast",
         "style": "Old School", "prestige": 70, "description": "The family business."},
        {"name": "Ironworks Pro", "short_name": "IWP", "region": "Midwest", "style": "Brawling!",
         "prestige": 400},
        {"name": "Harbor City Wrestling", "region": "Northeast"},
    ],
    "wrestlers": [{"name": "Vic Marlowe", "gimmick": "The dockworker", "alignment": "face"},
                  {"name": "Sal Brennan", "gimmick": "The heir", "alignment": "villain"}],
    "rivalries": [{"a": "Vic Marlowe", "b": "Sal Brennan", "reason": "the docks"},
                  {"a": "Vic Marlowe", "b": "Nobody Known"}],
}


def test_llm_draft_is_checked_field_by_field():
    random.seed(4)
    base = world_blueprint.rules_blueprint("1979 city wars")
    bp = world_blueprint.merge_llm(DRAFT, base)
    assert bp.source == "llm" and bp.start_date == "1979-01-01"
    assert [f.name for f in bp.federations] == ["Harbor City Wrestling", "Ironworks Pro"]
    iron = bp.federations[1]
    assert iron.prestige == 95 and iron.style in world_blueprint.STYLES and iron.short_name == "IWP"
    assert [w.alignment for w in bp.wrestlers] == ["face", ""]
    assert len(bp.rivalries) == 1
    assert (bp.economy_health, bp.industry_popularity) == (90, 85)


def test_llm_draft_without_federations_falls_back():
    base = world_blueprint.rules_blueprint("anything")
    assert world_blueprint.merge_llm({"federations": [{"name": "Only One"}]}, base) is None
    assert world_blueprint.merge_llm(None, base) is None


def test_build_uses_llm_when_allowed(fake_llm, monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == world_blueprint.FEATURE)
    fake_llm.queue("Here you go:\n" + json.dumps(DRAFT))
    bp = world_blueprint.build("1979 city wars")
    assert bp.source == "llm"
    assert "Premise: 1979 city wars" in fake_llm.calls[-1][-1].content


def test_build_falls_back_on_garbage(fake_llm, monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == world_blueprint.FEATURE)
    fake_llm.queue("I would love to help design this world, it sounds wonderful")
    assert world_blueprint.build("1979 city wars").source == "rules"


def test_build_skips_llm_when_off(fake_llm, monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: False)
    assert world_blueprint.build("territory").source == "rules"
    assert not fake_llm.calls


def test_world_builder_is_a_key_moment():
    assert "world_builder" in llm_policy.KEY_MOMENT_FEATURES


# ---------------------------------------------------------------------------
# Building the world
# ---------------------------------------------------------------------------

async def test_a_premise_world(db):
    world = await create_world(db, "Territories", premise="1987 territory days", world_config={"seed": 11})
    assert world.current_game_date == "1987-01-01"
    assert world.world_config["blueprint"]["source"] == "rules"
    assert world.description.startswith("It's 1987.")
    feds = list((await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).all())
    assert {f.style for f in feds} == {"Old School"}
    names = {w.name for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))}
    feuds = list((await db.scalars(select(StorylineDB).filter_by(world_id=world.id, storyline_type="feud"))).all())
    assert len(feuds) >= 2
    rivalry = world.world_config["blueprint"]["rivalries"][0]
    assert rivalry["a"] in names and rivalry["b"] in names
    # Wrestlers' birth years follow the world's year.
    w = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))).first()
    assert int(w.birth_date[:4]) == 1987 - w.age


async def test_same_seed_same_premise_same_world(db):
    a = await create_world(db, "A", premise="strong style japan", world_config={"seed": 5})
    b = await create_world(db, "B", premise="strong style japan", world_config={"seed": 5})
    names = lambda w: sorted(f.name for f in db.scalars(select(GameFederationDB).filter_by(world_id=w.id)))  # noqa: E731
    assert names(a) == names(b)


async def test_a_classic_world_is_unchanged(db):
    world = await create_world(db, "Classic", world_config={"seed": 5})
    assert "blueprint" not in world.world_config
    assert world.current_game_date == "2026-01-01"


@pytest.mark.parametrize("settings,server_enabled,builder_calls,storyline_calls", [
    pytest.param({"mode": "off"}, True, 0, 0, id="world-off"),
    pytest.param({"mode": "full"}, False, 0, 0, id="server-off"),
    pytest.param({"mode": "full", "daily_budget_usd": 0}, True, 0, 0, id="zero-budget"),
    pytest.param({"mode": "full", "overrides": {"storyline_booker": False}},
                 True, 1, 0, id="storyline-disabled"),
    pytest.param({"mode": "full", "daily_budget_usd": 0.01}, True, 1, 0, id="builder-spent-budget"),
    pytest.param({"mode": "key_moments"}, True, 1, 1, id="key-moments"),
    pytest.param({"mode": "full"}, True, 1, 1, id="full"),
])
async def test_initial_rivalries_share_the_world_llm_policy(
    db, monkeypatch, fake_llm, settings, server_enabled, builder_calls, storyline_calls,
):
    # A valid model blueprint may omit the optional rivalry reason. That
    # makes population ask the storyline booker after blueprint generation.
    draft = {**DRAFT, "rivalries": [{"a": "Vic Marlowe", "b": "Sal Brennan"}]}
    monkeypatch.setenv("LLMFED_USE_LLM", "1" if server_enabled else "0")
    fake_llm.cost_per_call = 0.01
    fake_llm.queue(json.dumps(draft))
    fake_llm.queue("TYPE: feud\nNAME: Dockside Reckoning\nDESCRIPTION: Vic and Sal fight for the harbor.")
    world = await create_world(db, "Harbor", premise="1979 city wars", world_config={"seed": 11, "llm": settings})
    world_id = world.id
    assert len(fake_llm.calls) == builder_calls + storyline_calls
    if builder_calls:
        assert world.world_config["blueprint"]["source"] == "llm"
        assert world.world_config["blueprint"]["rivalries"][0]["reason"] == ""
    async with async_sessionmaker(bind=db.bind, expire_on_commit=False)() as persisted:
        today = (await llm_policy.usage_report(persisted, persisted.get(WorldDB, world_id)))["today"]
        assert today["calls"] == builder_calls + storyline_calls
        assert today["cost_usd"] == pytest.approx(0.01 * (builder_calls + storyline_calls))
        assert today["by_feature"].get("world_builder", {}).get("calls", 0) == builder_calls
        assert today["by_feature"].get("storyline_booker", {}).get("calls", 0) == storyline_calls
        if storyline_calls:
            assert (persisted.scalar(select(func.count()).select_from(StorylineDB).filter_by(world_id=world_id, name="Dockside Reckoning")) or 0) == 1
    assert llm_policy.current_world_id() is None


async def test_clients_cannot_plant_a_scenario_or_blueprint(db):
    world = await create_world(db, "Sneaky", world_config={"seed": 1, "scenario": {"status": "won"},
                                                    "blueprint": {"source": "llm"}})
    assert "scenario" not in world.world_config and "blueprint" not in world.world_config


# ---------------------------------------------------------------------------
# Scenarios
# ---------------------------------------------------------------------------

async def _scenario_game(db, scenario_id, player_type="promoter"):
    player = await create_new_game(db, "host", {"name": "Goal World", "scenario": scenario_id, "world_config": {"seed": 3}},
                             {"player_type": player_type, "federation_name": "Mine"})
    return await db.get(WorldDB, player.world_id), player


async def test_scenario_sets_the_start(db):
    world, player = await _scenario_game(db, "profit_year")
    state = world.world_config["scenario"]
    fed = await db.get(GameFederationDB, player.federation_id)
    assert state["federation_id"] == fed.id and state["status"] == "active"
    assert (fed.budget, fed.prestige) == (25000, 15)
    assert state["deadline"] > state["start_date"]
    assert (await scenario_service.progress(db, world))["current"] == 25000


async def test_unknown_scenario_is_refused(db):
    with pytest.raises(ValueError):
        await create_world(db, "Nope", scenario="win_everything")


async def test_scenarios_need_a_promoter(db):
    with pytest.raises(ValueError):
        await create_new_game(db, "host", {"name": "W", "scenario": "make_a_star"},
                        {"player_type": "wrestler", "wrestler_name": "Me"})


async def test_scenario_is_won_when_the_goal_is_met(db):
    world, player = await _scenario_game(db, "profit_year")
    fed = await db.get(GameFederationDB, player.federation_id)
    assert await scenario_service.check(db, world, world.current_game_date) is None
    fed.budget = 61000
    line = await scenario_service.check(db, world, world.current_game_date)
    assert line.startswith("[SCENARIO]") and world.world_config["scenario"]["status"] == "won"
    assert await scenario_service.check(db, world, world.current_game_date) is None  # settled once


async def test_scenario_is_lost_at_the_deadline(db):
    world, _ = await _scenario_game(db, "make_a_star")
    deadline = world.world_config["scenario"]["deadline"]
    assert await scenario_service.check(db, world, deadline) is not None
    assert world.world_config["scenario"]["status"] == "lost"


async def test_going_broke_loses(db):
    world, player = await _scenario_game(db, "keep_the_lights_on")
    (await db.get(GameFederationDB, player.federation_id)).budget = -1
    await scenario_service.check(db, world, world.current_game_date)
    assert world.world_config["scenario"]["status"] == "lost"


async def test_star_goal_reads_the_roster(db):
    world, player = await _scenario_game(db, "make_a_star")
    star = (await db.scalars(select(GameWrestlerDB).filter_by(world_id=world.id))).first()
    (await db.execute(delete(ContractDB).filter_by(wrestler_id=star.id))).rowcount
    db.add(ContractDB(world_id=world.id, wrestler_id=star.id, federation_id=player.federation_id,
                      status="active", salary_weekly=1000, start_date=world.current_game_date,
                      end_date="2099-01-01"))
    star.popularity = 85
    await db.flush()
    await scenario_service.check(db, world, world.current_game_date)
    assert world.world_config["scenario"]["status"] == "won"


async def test_rank_goal(db):
    world, player = await _scenario_game(db, "ratings_war")
    fed = await db.get(GameFederationDB, player.federation_id)
    fed.prestige = 100
    await db.flush()
    assert (await scenario_service.progress(db, world))["current"] == 1
    await scenario_service.check(db, world, world.current_game_date)
    assert world.world_config["scenario"]["status"] == "won"


async def test_ticker_settles_the_scenario(db):
    from game_service.world_ticker import WorldTicker

    world, player = await _scenario_game(db, "profit_year")
    (await db.get(GameFederationDB, player.federation_id)).budget = 999999
    await db.commit()
    result = await WorldTicker(db, world.id).tick(1)
    assert (await db.get(WorldDB, world.id)).world_config["scenario"]["status"] == "won"
    assert "[SCENARIO]" in json.dumps(result)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

@pytest.fixture
async def api(db, monkeypatch):
    async def _override_get_db():
        yield db

    who = {"id": "host"}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    db.add(UserDB(id="stranger", username="stranger", email="s@example.test", password_hash="unused"))
    await db.commit()
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
        def as_user(uid):
            who["id"] = uid
            return client
        yield as_user


async def test_http_round_trip(api):
    catalog = (await api("host")).get("/game/scenarios").json()
    assert {s["id"] for s in catalog} == {s.id for s in scenario_service.SCENARIOS}
    made = (await api("host")).post("/game/new-game", json={
        "world": {"name": "Prompted", "premise": "lucha libre in the 90s", "scenario": "territory"},
        "player": {"player_type": "promoter", "federation_name": "Mine"},
    })
    assert made.status_code == 201, made.text
    world_id = made.json()["world_id"]
    got = (await api("host")).get(f"/game/worlds/{world_id}/scenario").json()["scenario"]
    assert got["id"] == "territory" and got["federation_name"] == "Mine" and got["days_left"] > 0
    assert (await api("stranger")).get(f"/game/worlds/{world_id}/scenario").status_code in (403, 404)
    world = (await api("host")).get(f"/game/worlds/{world_id}").json()
    assert world["current_game_date"] == "1985-01-01"  # a scenario's premise wins over the typed one


async def test_http_bad_scenario(api):
    response = (await api("host")).post("/game/new-game", json={
        "world": {"name": "Bad", "scenario": "nope"}, "player": {"player_type": "promoter"}})
    assert response.status_code == 400
