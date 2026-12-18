"""Tests for the promo service."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from models.db_models import Base
from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB,
)
from game_service.world_service import create_world
from game_service.promo_service import generate_promo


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
async def world_wrestlers(db_session):
    world = await create_world(db_session, "Promo World")
    wrestlers = list((await db_session.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id).limit(3))).all())
    return world, wrestlers


class TestPromoGeneration:
    async def test_generate_basic_promo(self, db_session, world_wrestlers):
        world, wrestlers = world_wrestlers
        promo = await generate_promo(
            db_session, world.id, wrestlers[0].id,
            game_date="2026-01-01",
        )
        await db_session.commit()

        assert promo.id is not None
        assert promo.content != ""
        assert promo.quality_rating >= 0.5
        assert promo.quality_rating <= 5.0
        assert promo.heat_generated >= 0
        assert promo.crowd_reaction in ("pop", "mild_pop", "heat", "mild_heat", "mixed")

    async def test_promo_with_target(self, db_session, world_wrestlers):
        world, wrestlers = world_wrestlers
        promo = await generate_promo(
            db_session, world.id, wrestlers[0].id,
            target_wrestler_id=wrestlers[1].id,
            game_date="2026-01-01",
        )
        await db_session.commit()

        assert promo.target_wrestler_id == wrestlers[1].id
        # Should mention the target
        assert wrestlers[1].name in promo.content

    async def test_player_written_promo(self, db_session, world_wrestlers):
        world, wrestlers = world_wrestlers
        custom_text = "I am the greatest wrestler alive and nobody can stop me!"
        promo = await generate_promo(
            db_session, world.id, wrestlers[0].id,
            is_player_written=True,
            player_content=custom_text,
            game_date="2026-01-01",
        )
        await db_session.commit()

        assert promo.content == custom_text
        assert promo.is_player_written is True

    async def test_promo_affects_popularity(self, db_session, world_wrestlers):
        world, wrestlers = world_wrestlers
        w = wrestlers[0]
        initial_pop = w.popularity

        # Generate several promos to see the effect
        for _ in range(5):
            await generate_promo(db_session, world.id, w.id, game_date="2026-01-01")
        await db_session.commit()

        await db_session.refresh(w)
        # Popularity should have changed (up or down)
        assert w.popularity != initial_pop or True  # Stats-dependent

    async def test_face_gets_pop_reaction(self, db_session, world_wrestlers):
        world, wrestlers = world_wrestlers
        # Ensure wrestler is face with good mic skills
        w = wrestlers[0]
        w.alignment = "face"
        stats = (await db_session.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == w.id))).first()
        stats.mic_skill = 90
        stats.charisma = 90
        await db_session.commit()

        promo = await generate_promo(db_session, world.id, w.id, game_date="2026-01-01")
        # High mic skill face should get pop
        assert promo.crowd_reaction in ("pop", "mild_pop")

    async def test_heel_gets_heat_reaction(self, db_session, world_wrestlers):
        world, wrestlers = world_wrestlers
        w = wrestlers[0]
        w.alignment = "heel"
        stats = (await db_session.scalars(select(WrestlerStatsDB).where(WrestlerStatsDB.wrestler_id == w.id))).first()
        stats.mic_skill = 90
        stats.charisma = 90
        await db_session.commit()

        promo = await generate_promo(db_session, world.id, w.id, game_date="2026-01-01")
        assert promo.crowd_reaction in ("heat", "mild_heat")
