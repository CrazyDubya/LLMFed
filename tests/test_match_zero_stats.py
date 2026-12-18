"""The DB-to-simulator boundary must preserve zero morale, conditioning and manager stats."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from core_engine.match_engine import MatchResult, MatchSimulator, simulate_match_from_db
from models.game_models import (
    Base, GameWrestlerDB, ManagerClientDB, ManagerDB, MatchDB, MatchParticipantDB,
    WorldDB, WrestlerStatsDB,
)


@pytest.fixture
async def match_inputs(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    captured = {"participants": [], "managers": []}

    def capture_inputs(simulator, participants):
        captured["participants"].extend(participants)
        captured["managers"].extend(simulator.managers)
        return MatchResult()

    monkeypatch.setattr(MatchSimulator, "simulate", capture_inputs)
    try:
        async with async_sessionmaker(bind=engine, expire_on_commit=False)() as db:
            world = WorldDB(name="Zero match inputs")
            db.add(world)
            await db.flush()
            wrestlers = [GameWrestlerDB(world_id=world.id, name=name, morale=50) for name in ("A", "B")]
            match = MatchDB(world_id=world.id, match_type="singles")
            db.add_all([*wrestlers, match])
            await db.flush()
            for wrestler in wrestlers:
                db.add(WrestlerStatsDB(wrestler_id=wrestler.id, technical=100))
                db.add(MatchParticipantDB(match_id=match.id, wrestler_id=wrestler.id, role="competitor"))
            await db.flush()
            yield db, match, wrestlers, captured
    finally:
        await engine.dispose()


@pytest.mark.parametrize("morale,expected", [(0, 0), (65, 65), (None, 50)])
async def test_match_input_preserves_zero_morale(match_inputs, morale, expected):
    db, match, wrestlers, captured = match_inputs
    wrestlers[0].morale = morale
    await db.flush()

    await simulate_match_from_db(db, match)
    state = next(p for p in captured["participants"] if p.wrestler_id == wrestlers[0].id)
    assert state._morale == expected


@pytest.mark.parametrize("conditioning,expected_technical", [(0, 85), (100, 100), (None, 95)])
async def test_match_input_preserves_zero_conditioning(match_inputs, conditioning, expected_technical):
    db, match, wrestlers, captured = match_inputs
    stats = (await db.scalars(select(WrestlerStatsDB).filter_by(wrestler_id=wrestlers[0].id))).one()
    stats.conditioning_level = conditioning
    await db.flush()

    await simulate_match_from_db(db, match)
    state = next(p for p in captured["participants"] if p.wrestler_id == wrestlers[0].id)
    # With neutral morale and no ring rust, a 100 technical skill gets the
    # conditioning factor: 85% at zero, 100% at full, and 95% at the default 70.
    assert state.stats["technical"] == expected_technical


@pytest.mark.parametrize("stat", ["interference_skill", "cunning"])
@pytest.mark.parametrize("value,expected", [(0, 0), (65, 65), (None, 50)])
async def test_match_manager_input_preserves_zero_stats(match_inputs, stat, value, expected):
    db, match, wrestlers, captured = match_inputs
    manager = ManagerDB(world_id=match.world_id, name="Ringside manager")
    db.add(manager)
    await db.flush()
    setattr(manager, stat, value)
    db.add(ManagerClientDB(world_id=match.world_id, manager_id=manager.id, client_wrestler_id=wrestlers[0].id))
    await db.flush()

    await simulate_match_from_db(db, match)
    assert len(captured["managers"]) == 1
    assert getattr(captured["managers"][0], stat) == expected
