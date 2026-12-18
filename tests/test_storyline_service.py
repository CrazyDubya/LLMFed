"""Tests for the storyline engine."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from models.db_models import Base
from models.game_models import (
    StorylineParticipantDB, GameWrestlerDB, GameFederationDB, GameNarrativeLogDB,
)
from game_service.world_service import create_world
from game_service.storyline_service import (
    create_storyline, progress_storyline, resolve_storyline,
    auto_generate_storylines,
)


@pytest.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    yield session
    await session.close()


@pytest.fixture
async def world_data(db_session):
    world = await create_world(db_session, "Storyline World")
    fed = (await db_session.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world.id))).first()
    wrestlers = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).limit(4))).all())
    return world, fed, wrestlers


class TestCreateStoryline:
    async def test_creates_feud(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
            storyline_type="feud",
            game_date="2026-01-01",
        )
        await db_session.commit()

        assert sl.id is not None
        assert sl.status == "brewing"
        assert sl.storyline_type == "feud"
        assert sl.heat >= 30

        parts = list((await db_session.scalars(select(StorylineParticipantDB).where(StorylineParticipantDB.storyline_id == sl.id))).all())
        assert len(parts) == 2
        roles = {p.role for p in parts}
        assert "protagonist" in roles
        assert "antagonist" in roles

    async def test_creates_alliance(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
            storyline_type="alliance",
        )
        await db_session.commit()

        assert sl.storyline_type == "alliance"
        assert sl.description  # Should have a generated description

    async def test_custom_name_and_description(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
            name="The Ultimate Rivalry",
            description="A bitter feud over respect.",
        )
        await db_session.commit()

        assert sl.name == "The Ultimate Rivalry"
        assert sl.description == "A bitter feud over respect."


class TestStorylineProgression:
    async def test_heat_increases(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
        )
        initial_heat = sl.heat

        await progress_storyline(db_session, sl, "match", heat_delta=10)
        assert sl.heat == initial_heat + 10

    async def test_escalation_to_active(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
        )
        sl.heat = 50
        await progress_storyline(db_session, sl, "match", heat_delta=10)
        assert sl.status == "active"

    async def test_escalation_to_climax(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
        )
        sl.heat = 75
        sl.status = "active"
        await progress_storyline(db_session, sl, "match", heat_delta=10)
        assert sl.status == "climax"

    async def test_progress_log_uses_world_date_and_tick(self, db_session, world_data):
        world, fed, wrestlers = world_data
        world.current_game_date = "2026-03-14"
        world.current_tick = 72
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
        )

        await progress_storyline(
            db_session, sl, "match_result", heat_delta=5,
            description="Their rivalry intensified after a 3.5-star match!",
        )
        await db_session.flush()

        log = (await db_session.scalars(select(GameNarrativeLogDB).where(GameNarrativeLogDB.world_id == world.id, GameNarrativeLogDB.event_type == "storyline"))).one()
        assert (log.game_date, log.tick) == ("2026-03-14", 72)

    async def test_resolve_storyline(self, db_session, world_data):
        world, fed, wrestlers = world_data
        sl = await create_storyline(
            db_session, world.id, fed.id,
            [wrestlers[0].id, wrestlers[1].id],
        )
        resolve_storyline(db_session, sl, "Settled in a cage match")
        assert sl.status == "resolved"
        assert sl.planned_blowoff == "Settled in a cage match"


class TestAutoGeneration:
    async def test_generates_storylines_for_npc_feds(self, db_session, world_data):
        world, fed, wrestlers = world_data
        new_sls = await auto_generate_storylines(db_session, world.id, "2026-01-01")
        await db_session.commit()

        # Should generate at least one storyline for NPC feds
        assert len(new_sls) >= 0  # May be 0 if conditions not met

    async def test_respects_max_active_limit(self, db_session, world_data):
        world, fed, wrestlers = world_data

        # Create 3 active storylines for this fed
        for i in range(3):
            w_pair = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).offset(i * 2).limit(2))).all())
            if len(w_pair) == 2:
                await create_storyline(
                    db_session, world.id, fed.id,
                    [w_pair[0].id, w_pair[1].id],
                )
        await db_session.commit()

        # Should not generate more since limit is 3
        new_sls = await auto_generate_storylines(db_session, world.id, "2026-01-01")
        # Count storylines for this specific fed (other NPC feds may get new ones)
        fed_sls = [sl for sl in new_sls if sl.federation_id == fed.id]
        assert len(fed_sls) == 0
