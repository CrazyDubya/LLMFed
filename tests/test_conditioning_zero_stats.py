"""Weekly recovery starts from the recorded conditioning, including zero."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from game_service.wrestler_lifecycle_service import load_conditioning_data, update_conditioning
from models.game_models import (
    Base, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
)


@pytest.mark.parametrize("batched", [False, True])
@pytest.mark.parametrize("worked,rest_gain", [(False, 3), (True, 1)])
@pytest.mark.parametrize("conditioning,starting_value", [(0, 0), (70, 70), (None, 70)])
async def test_conditioning_recovery_preserves_zero(conditioning, starting_value, worked, rest_gain, batched):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    try:
        async with async_sessionmaker(bind=engine, expire_on_commit=False)() as db:
            world = WorldDB(name="Conditioning recovery")
            db.add(world)
            await db.flush()
            wrestler = GameWrestlerDB(world_id=world.id, name="Tired wrestler")
            fed = GameFederationDB(world_id=world.id, name="Training federation")
            db.add_all([wrestler, fed])
            await db.flush()
            stats = WrestlerStatsDB(wrestler_id=wrestler.id)
            db.add(stats)
            await db.flush()
            stats.conditioning_level = conditioning
            day = "2026-06-15"
            if worked:
                show = ShowDB(world_id=world.id, federation_id=fed.id, name="Weekly", game_date=day)
                match = MatchDB(world_id=world.id, is_completed=True)
                db.add_all([show, match])
                await db.flush()
                db.add(MatchParticipantDB(match_id=match.id, wrestler_id=wrestler.id))
                db.add(ShowSegmentDB(show_id=show.id, position=0, segment_type="match", match_id=match.id))
            await db.flush()
            data = await load_conditioning_data(db, world.id, day) if batched else None

            await update_conditioning(db, wrestler, day, conditioning_data=data)
            await db.commit()
            await db.refresh(stats)
            assert stats.conditioning_level == starting_value + rest_gain
    finally:
        await engine.dispose()
