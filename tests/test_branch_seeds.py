"""Branches that replay their seed, branches that take a new one, and replaying from day one."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import llm_policy, rng
from game_service.replay_service import differing_tables, replay_from_day_one, world_fingerprint
from game_service.snapshot_service import create_snapshot, restore_snapshot
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models import ids
from models.game_models import Base, GameFederationDB, PlayerDB, WorldDB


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
async def ten_days_in(db):
    """A seeded world run ten days, checkpointed, then run ten more."""
    world = await create_world(db, "Original", world_config={"seed": 77})
    await WorldTicker(db, world.id).tick(10)
    snapshot = (await create_snapshot(db, world.id))["data"]
    await WorldTicker(db, world.id).tick(10)
    return world.id, snapshot


async def test_a_replay_branch_plays_out_the_same(db, ten_days_in):
    original, snapshot = ten_days_in
    result = await restore_snapshot(db, snapshot)
    assert (result["seed_mode"], result["seed"]) == ("replay", 77)
    await WorldTicker(db, result["world_id"]).tick(10)
    assert differing_tables(await world_fingerprint(db, original), await world_fingerprint(db, result["world_id"])) == []


async def test_branch_ids_move_into_the_branch_namespace(db, ten_days_in):
    original, snapshot = ten_days_in
    branch = (await restore_snapshot(db, snapshot))["world_id"]
    before = {f.name: f.id for f in await db.scalars(select(GameFederationDB).filter_by(world_id=original))}
    after = {f.name: f.id for f in await db.scalars(select(GameFederationDB).filter_by(world_id=branch))}
    assert before.keys() == after.keys()
    for name, old in before.items():
        new = after[name]
        assert new != old
        assert new == ids.rebase(old, branch)
        assert ids.stable_key(new) == ids.stable_key(old)  # Same weekly show day


async def test_an_alternate_branch_goes_differently(db, ten_days_in):
    original, snapshot = ten_days_in
    result = await restore_snapshot(db, snapshot, seed_mode="alternate", seed=5)
    assert (result["seed_mode"], result["seed"]) == ("alternate", 5)
    assert rng.world_seed(await db.get(WorldDB, result["world_id"])) == 5
    await WorldTicker(db, result["world_id"]).tick(10)
    assert "matches" in differing_tables(
        await world_fingerprint(db, original), await world_fingerprint(db, result["world_id"]),
    )


async def test_an_alternate_branch_without_a_seed_gets_a_new_one(db, ten_days_in):
    _, snapshot = ten_days_in
    result = await restore_snapshot(db, snapshot, seed_mode="alternate")
    assert isinstance(result["seed"], int) and result["seed"] != 77


async def test_seed_choice_is_checked(db, ten_days_in):
    _, snapshot = ten_days_in
    with pytest.raises(ValueError, match="seed_mode"):
        await restore_snapshot(db, snapshot, seed_mode="sideways")
    with pytest.raises(ValueError, match="alternate"):
        await restore_snapshot(db, snapshot, seed=3)


async def test_restoring_in_place_replays_the_same_days(db):
    world = await create_world(db, "Undo", world_config={"seed": 31})
    world_id = world.id
    await WorldTicker(db, world_id).tick(5)
    snapshot = (await create_snapshot(db, world_id))["data"]
    await WorldTicker(db, world_id).tick(7)
    first = await world_fingerprint(db, world_id)
    await restore_snapshot(db, snapshot, target_world_id=world_id, create_new_world=False)
    db.expire_all()
    await WorldTicker(db, world_id).tick(7)
    assert differing_tables(first, await world_fingerprint(db, world_id)) == []


async def test_replay_from_day_one_matches(db, ten_days_in):
    original, _ = ten_days_in
    result = await replay_from_day_one(db, original)
    assert result["days"] == 20
    assert result["compared"] and result["matches"], result["differences"]
    assert result["notes"] == []
    replay = await db.get(WorldDB, result["replay_world_id"])
    assert replay.is_active is False  # The scheduler leaves it alone
    assert replay.current_tick == 20


async def test_replay_from_day_one_names_what_it_cant_replay(db):
    world = await create_world(db, "Played", world_config={"seed": 8})
    llm_policy.set_settings(world, {"mode": "full"})
    db.add(PlayerDB(user_id="someone", world_id=world.id, player_type="promoter"))
    await db.commit()
    result = await replay_from_day_one(db, world.id, days=0)
    assert result["compared"] and result["matches"]
    assert len(result["notes"]) == 2


async def test_replay_needs_a_seed_and_the_same_length_to_compare(db):
    world = await create_world(db, "Old")
    world.world_config = {}
    await db.commit()
    with pytest.raises(ValueError, match="before worlds had seeds"):
        await replay_from_day_one(db, world.id)
    world.world_config = {"seed": 4}
    await WorldTicker(db, world.id).tick(2)
    await db.commit()
    result = await replay_from_day_one(db, world.id, days=1)
    assert not result["compared"] and not result["matches"]
