"""Same seed, same world: ids, ordering and four weeks of play match exactly."""

from sqlalchemy.ext.asyncio import create_async_engine
import json
import threading
import uuid

from sqlalchemy import DateTime, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import rng
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models import ids
from models.game_models import Base, GameFederationDB, GameWrestlerDB


def _norm(value, world_id):
    """Drop what is meant to differ between two worlds: the world id and id namespaces."""
    if isinstance(value, str):
        if value == world_id:
            return "WORLD"
        if ids.is_world_id(value):
            return "ID:" + ids.stable_key(value)
        return value.replace(world_id, "WORLD")
    if isinstance(value, list):
        return [_norm(v, world_id) for v in value]
    if isinstance(value, dict):
        return {_norm(k, world_id): _norm(v, world_id) for k, v in value.items()}
    return value


async def _fingerprint(seed, days):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    db = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        world = await create_world(db, "Twin", world_config={"seed": seed})
        result = await WorldTicker(db, world.id).tick(days)
        out = {"ticks": _norm(result, world.id), "world_id": world.id}
        for table in Base.metadata.sorted_tables:
            columns = [c for c in table.c if not isinstance(c.type, DateTime)]
            rows = [_norm(dict(r), world.id) for r in (await db.execute(select(*columns))).mappings()]
            out[table.name] = sorted(json.dumps(r, sort_keys=True, default=str) for r in rows)
        return out
    finally:
        await db.close()
        await engine.dispose()


def _same(a, b):
    return {k for k in a if k != "world_id" and a[k] != b[k]}


async def test_two_worlds_from_one_seed_play_four_weeks_the_same(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    a = await _fingerprint(1234, 28)
    b = await _fingerprint(1234, 28)
    assert a["world_id"] != b["world_id"]
    assert _same(a, b) == set()
    assert len(a["matches"]) > 20  # Four weeks of shows actually ran


async def test_a_different_seed_makes_a_different_world(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    assert _same(await _fingerprint(1, 0), await _fingerprint(2, 0))


async def test_concurrent_ticks_stay_isolated(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    expected = await _fingerprint(99, 7)
    results = {}

    def run(name):
        import asyncio
        results[name] = asyncio.run(_fingerprint(99, 7))

    threads = [threading.Thread(target=run, args=(n,)) for n in ("x", "y")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert _same(results["x"], expected) == set()
    assert _same(results["y"], expected) == set()


async def test_seeded_world_ids_are_namespaced_and_never_collide():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    db = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        one = await create_world(db, "One", world_config={"seed": 5})
        two = await create_world(db, "Two", world_config={"seed": 5})  # Same seed, same database
        ones = [w.id for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=one.id).order_by(GameWrestlerDB.id))]
        twos = [w.id for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=two.id).order_by(GameWrestlerDB.id))]
        assert ones and not set(ones) & set(twos)
        assert all(ids.is_world_id(i) for i in ones + twos)
        assert {i[:8] for i in ones} == {f"{ids.namespace_for(one.id):08x}"}
        assert [ids.stable_key(i) for i in ones] == [ids.stable_key(i) for i in twos]  # Same order
    finally:
        await db.close()
        await engine.dispose()


def test_ids_outside_a_seeded_step_stay_random():
    assert uuid.UUID(ids.new_id()).version == 4
    with rng.seeded(5, "x"):  # No world: game randomness only
        assert uuid.UUID(ids.new_id()).version == 4
    with rng.seeded(None, "x", world_id="w"):  # Unseeded world
        assert uuid.UUID(ids.new_id()).version == 4
    with rng.seeded(5, "x", world_id="w"):
        first = ids.new_id()
    with rng.seeded(5, "x", world_id="w"):
        assert ids.new_id() == first


def test_minting_ids_does_not_change_the_games_random_draws():
    with rng.seeded(5, "x"):
        plain = [rng.random.random() for _ in range(3)]
    with rng.seeded(5, "x", world_id="w"):
        ids.new_id()
        minted = [rng.random.random() for _ in range(3)]
    assert plain == minted


def test_existing_random_ids_keep_their_show_day():
    old = str(uuid.uuid4())
    assert ids.stable_key(old) == old
    assert ids.rebase(old, "elsewhere") == old


async def test_unseeded_old_worlds_still_tick(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    db = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        world = await create_world(db, "Legacy", world_config={"seed": 8})
        world.world_config = {}  # As if made before seeds existed
        await db.commit()
        await WorldTicker(db, world.id).tick(2)
        fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id))).first()
        assert fed is not None
    finally:
        await db.close()
        await engine.dispose()
