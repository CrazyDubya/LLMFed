"""The creative plan for player federations: drafting, roster sync, edits, drift and title shots."""

from sqlalchemy.ext.asyncio import create_async_engine
import random

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import creative_plan_service as plan_service
from game_service import intent_service
from game_service.lifecycle_constants import VISION_MIN_ROSTER
from game_service.world_service import _create_player_federation, create_world
from models.game_models import (
    Base,
    BookingVisionDB,
    ChampionshipDB,
    ContractDB,
    GameWrestlerDB,
    PPVEventDB,
    WrestlerPushDB,
)


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest.fixture
async def world(db):
    made = await create_world(db, "Creative", world_config={"seed": 3, "intergender": True})
    await db.commit()
    return made


@pytest.fixture
async def fed(db, world):
    return await _create_player_federation(db, world.id, {"federation_name": "Summit Wrestling"})


async def _sign(db, world, fed, name, popularity=50):
    w = GameWrestlerDB(world_id=world.id, name=name, popularity=popularity, age=30)
    db.add(w)
    await db.flush()
    db.add(ContractDB(world_id=world.id, federation_id=fed.id, wrestler_id=w.id,
                      start_date=world.current_game_date))
    await db.flush()
    return w


async def _full_roster(db, world, fed):
    signed = [await _sign(db, world, fed, f"Worker {i}", popularity=80 - 10 * i) for i in range(VISION_MIN_ROSTER)]
    await plan_service.sync_player_vision(db, fed, world.current_game_date)
    return signed, await plan_service.get_vision(db, fed.id)


def _tier_of(vision, wid):
    return next((t for t, ids in vision.push_tiers.items() if wid in ids), None)


async def test_new_player_federation_gets_an_empty_suggested_plan(db, world, fed):
    vision = await plan_service.get_vision(db, fed.id)
    assert vision is not None and vision.identity
    assert not any(vision.push_tiers.values())
    assert vision.adaptation_log[-1]["reason"] == "drafted"


async def test_plan_fills_in_once_the_roster_is_big_enough_and_push_rows_follow(db, world, fed):
    first = await _sign(db, world, fed, "Early Bird")
    assert await plan_service.sync_player_vision(db, fed, world.current_game_date) == []
    assert not any((await plan_service.get_vision(db, fed.id)).push_tiers.values())

    for i in range(VISION_MIN_ROSTER - 1):
        await _sign(db, world, fed, f"Signing {i}")
    lines = await plan_service.sync_player_vision(db, fed, world.current_game_date)
    assert lines and "suggested creative plan" in lines[0]
    vision = await plan_service.get_vision(db, fed.id)
    assert _tier_of(vision, first.id) is not None
    pushes = (await db.scalar(select(func.count()).select_from(WrestlerPushDB).filter_by(federation_id=fed.id)) or 0)
    assert pushes == VISION_MIN_ROSTER
    assert (await db.scalar(select(func.count()).select_from(BookingVisionDB).filter_by(federation_id=fed.id)) or 0) == 1


async def test_drafting_does_not_move_the_world_random_sequence(db, world, fed):
    for i in range(VISION_MIN_ROSTER):
        await _sign(db, world, fed, f"Signing {i}")
    random.seed(99)
    expected = [random.random() for _ in range(3)]
    random.seed(99)
    await plan_service.draft_vision(db, fed, world.current_game_date, reason="test")
    assert [random.random() for _ in range(3)] == expected


async def test_later_signings_are_penciled_in_and_departures_dropped(db, world, fed):
    signed, vision = await _full_roster(db, world, fed)
    rookie = await _sign(db, world, fed, "Rookie")
    await plan_service.sync_player_vision(db, fed, world.current_game_date)
    assert _tier_of(vision, rookie.id) == "midcard"
    assert (await db.scalars(select(WrestlerPushDB).filter_by(federation_id=fed.id, wrestler_id=rookie.id))).one().push_tier == "midcard"
    assert "Rookie penciled in" in vision.adaptation_log[-1]["change"]

    (await db.execute(update(ContractDB).filter_by(wrestler_id=signed[0].id).values({"status": "released"}))).rowcount
    await plan_service.sync_player_vision(db, fed, world.current_game_date)
    assert _tier_of(vision, signed[0].id) is None


async def test_moving_a_wrestler_up_syncs_the_push_row_and_logs_it(db, world, fed):
    signed, vision = await _full_roster(db, world, fed)
    low = signed[-1]
    await plan_service.update_vision(db, fed, vision, {"tiers": {low.id: "main_event"}}, world.current_game_date)
    assert _tier_of(vision, low.id) == "main_event"
    push = (await db.scalars(select(WrestlerPushDB).filter_by(federation_id=fed.id, wrestler_id=low.id))).one()
    assert push.push_tier == "main_event" and push.direction == "rising" and push.protected
    assert vision.adaptation_log[-1]["reason"] == "promoter"
    assert sum(ids.count(low.id) for ids in vision.push_tiers.values()) == 1


@pytest.mark.parametrize("bad, message", [
    ({"tiers": {"nobody": "midcard"}}, "isn't on your roster"),
    ({"tiers": {"SELF": "legend"}}, "unknown tier"),
    ({"title_pipelines": {"TITLE": {"next_challengers": ["HOLDER"]}}}, "can't challenge for their own"),
    ({"title_pipelines": {"TITLE": {"next_challengers": ["A", "B", "C", "D"]}}}, "up to 3"),
    ({"title_pipelines": {"elsewhere": {"next_challengers": []}}}, "isn't one of your active titles"),
    ({"planned_storylines": [{"wrestler_ids": ["A"], "type": "feud"}]}, "two to four"),
    ({"planned_storylines": [{"wrestler_ids": ["A", "B"], "target_ppv_id": "old"}]}, "upcoming PPVs"),
    ({"trajectories": {"A": {"status": "chiseled"}}}, "penciled or ink"),
    ({"planned_storylines": [{"wrestler_ids": ["A", "B"], "status": "chiseled"}]}, "penciled, ink"),
])
async def test_bad_edits_are_refused_and_change_nothing(db, world, fed, bad, message):
    signed, vision = await _full_roster(db, world, fed)
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, division="open"))).one()
    title.current_holder_id = signed[0].id
    db.add(PPVEventDB(id="old", world_id=world.id, federation_id=fed.id, name="Gone", scheduled_date="2000-01-01"))
    await db.flush()
    ids = {"SELF": signed[1].id, "HOLDER": signed[0].id, "TITLE": title.id,
           "A": signed[1].id, "B": signed[2].id, "C": signed[3].id, "D": signed[0].id}

    def fill(value):
        if isinstance(value, dict):
            return {ids.get(k, k): fill(v) for k, v in value.items()}
        if isinstance(value, list):
            return [fill(v) for v in value]
        return ids.get(value, value)

    before = {t: list(v) for t, v in vision.push_tiers.items()}
    changes = {"tiers": {signed[-1].id: "main_event"}, **fill(bad)} if "tiers" not in bad else fill(bad)
    with pytest.raises(ValueError, match=message):
        await plan_service.update_vision(db, fed, vision, changes, world.current_game_date)
    assert vision.push_tiers == before


async def test_pipelines_storylines_and_trajectories_are_saved(db, world, fed):
    signed, vision = await _full_roster(db, world, fed)
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, division="open"))).one()
    db.add(PPVEventDB(id="ppv", world_id=world.id, federation_id=fed.id, name="Summit Slam",
                      scheduled_date="2099-01-01"))
    await db.flush()
    await plan_service.update_vision(db, fed, vision, {
        "identity": "  The workrate company ",
        "title_pipelines": {title.id: {"next_challengers": [signed[2].id, signed[1].id], "planned_reign_weeks": 12}},
        "planned_storylines": [{"wrestler_ids": [signed[0].id, signed[3].id], "type": "feud",
                                "target_ppv_id": "ppv", "notes": "Build to the big one"}],
        "trajectories": {signed[3].id: {"direction": "rising", "target_tier": "upper_midcard", "status": "ink"}},
    }, world.current_game_date)
    plan = await plan_service.serialize(db, fed, vision, world.current_game_date)
    assert plan["identity"] == "The workrate company"
    pipeline = next(p for p in plan["title_pipelines"] if p["championship_id"] == title.id)
    assert [c["name"] for c in pipeline["next_challengers"]] == [signed[2].name, signed[1].name]
    assert pipeline["planned_reign_weeks"] == 12
    assert plan["planned_storylines"][0]["target_ppv_name"] == "Summit Slam"
    assert any(t["wrestler_id"] == signed[3].id and t["status"] == "ink" for t in plan["trajectories"])


async def test_adapted_storyline_statuses_can_be_sent_back(db, world, fed):
    """Injury and departure adaptation marks plans delayed or cancelled; a later edit must not reject them."""
    signed, vision = await _full_roster(db, world, fed)
    await plan_service.update_vision(db, fed, vision, {"planned_storylines": [
        {"wrestler_ids": [signed[0].id, signed[1].id], "status": "delayed"},
        {"wrestler_ids": [signed[2].id, signed[3].id], "status": "cancelled"},
    ]}, world.current_game_date)
    assert [p["status"] for p in vision.planned_storylines] == ["delayed", "cancelled"]


async def test_drift_warnings_name_hot_and_cold_acts(db, world, fed):
    signed, vision = await _full_roster(db, world, fed)
    await plan_service.update_vision(db, fed, vision, {"tiers": {signed[0].id: "jobber", signed[-1].id: "main_event"}},
                               world.current_game_date)
    signed[0].popularity, signed[-1].popularity = 80, 40
    warnings = {w["wrestler_id"]: w for w in (await plan_service.serialize(
        db, fed, vision, world.current_game_date))["drift_warnings"]}
    assert warnings[signed[0].id]["kind"] == "hot"
    cold = warnings[signed[-1].id]
    assert cold["kind"] == "cold" and "30 below what that tier expects (70)" in cold["message"]


async def test_granted_title_shot_moves_the_wrestler_to_the_front_of_the_line(db, world, fed):
    signed, vision = await _full_roster(db, world, fed)
    title = (await db.scalars(select(ChampionshipDB).filter_by(federation_id=fed.id, division="open"))).one()
    title.current_holder_id = signed[0].id
    await plan_service.update_vision(db, fed, vision, {"title_pipelines": {
        title.id: {"next_challengers": [signed[1].id, signed[2].id, signed[3].id]}}}, world.current_game_date)
    rookie = await _sign(db, world, fed, "Rookie")
    intent = await intent_service.create_intent(db, world.id, rookie.id, "title_shot", world.current_game_date,
                                          federation_id=fed.id, championship_id=title.id, enforce_caps=False)
    await intent_service.resolve_intent(db, intent, "grant", world.current_game_date)
    assert vision.title_pipelines[title.id]["next_challengers"] == [rookie.id, signed[1].id, signed[2].id]


async def test_rivals_see_only_identity_and_goal(db, world, fed):
    shown = await plan_service.public_identity(db, fed)
    assert set(shown) == {"federation_id", "name", "identity", "long_term_goal"}
