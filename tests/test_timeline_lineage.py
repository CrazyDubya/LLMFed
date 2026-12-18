from sqlalchemy import select
"""A branch records where it came from, so two timelines can be lined up."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from game_service.snapshot_service import LINEAGE_KEY, create_snapshot, restore_snapshot
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import (
    Base, ChampionshipDB, GameFederationDB, GameWrestlerDB, WorldDB,
)


@pytest.fixture
async def db(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    await session.close()
    await engine.dispose()


@pytest.fixture
async def origin(db):
    world = await create_world(db, "Origin", world_config={"seed": 41})
    await WorldTicker(db, world.id).tick(3)
    return world


async def _lineage(db, world_id):
    return ((await db.get(WorldDB, world_id, populate_existing=True)).world_config or {}).get(LINEAGE_KEY)


async def _names(db, model, world_id):
    return {row.id: row.name for row in (await db.scalars(select(model).filter_by(world_id=world_id))).all()}


async def test_a_branch_records_its_origin_and_maps_every_wrestler(db, origin):
    snapshot = await create_snapshot(db, origin.id)
    result = await restore_snapshot(db, snapshot["data"], snapshot_id="checkpoint-1")

    lineage = await _lineage(db, result["world_id"])
    assert lineage["origin_world_id"] == origin.id
    assert lineage["parent_world_id"] == origin.id
    assert lineage["snapshot_id"] == "checkpoint-1"
    assert lineage["branched_at_date"] == origin.current_game_date
    assert lineage["path"] == [{"world_id": origin.id, "branched_at_date": origin.current_game_date}]
    for table, model in (("game_wrestlers", GameWrestlerDB),
                         ("game_federations", GameFederationDB),
                         ("championships", ChampionshipDB)):
        here = await _names(db, model, origin.id)
        there = await _names(db, model, result["world_id"])
        mapping = lineage["id_map"][table]
        assert set(mapping) == set(here), table
        assert {there[new] for new in mapping.values()} == set(here.values()), table
        assert all(here[old] == there[new] for old, new in mapping.items()), table


async def test_a_branch_of_a_branch_maps_back_to_the_first_world(db, origin):
    left_origin = origin.current_game_date
    first = await restore_snapshot(db, (await create_snapshot(db, origin.id))["data"])
    await WorldTicker(db, first["world_id"]).tick(2)
    left_first = (await db.get(WorldDB, first["world_id"])).current_game_date
    second = await restore_snapshot(db, (await create_snapshot(db, first["world_id"]))["data"])

    lineage = await _lineage(db, second["world_id"])
    assert lineage["origin_world_id"] == origin.id
    assert lineage["parent_world_id"] == first["world_id"]
    assert lineage["path"] == [{"world_id": origin.id, "branched_at_date": left_origin},
                               {"world_id": first["world_id"], "branched_at_date": left_first}]
    assert left_first > left_origin
    here = await _names(db, GameWrestlerDB, origin.id)
    there = await _names(db, GameWrestlerDB, second["world_id"])
    mapping = lineage["id_map"]["game_wrestlers"]
    assert set(mapping) == set(here)
    assert all(here[old] == there[new] for old, new in mapping.items())


async def test_overwriting_a_world_with_its_own_checkpoint_adds_no_lineage(db, origin):
    snapshot = await create_snapshot(db, origin.id)
    branch = await restore_snapshot(db, snapshot["data"])
    assert branch["is_branch"] and await _lineage(db, branch["world_id"])

    await restore_snapshot(db, snapshot["data"], target_world_id=origin.id, create_new_world=False)
    assert await _lineage(db, origin.id) is None
