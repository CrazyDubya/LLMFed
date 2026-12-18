"""
Tests for the wrestler persona duality system.

Covers: backstory generation, gimmick creation/evolution, life events,
social media posts, persona-aware promos, kayfabe collision detection.
"""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
import random
from unittest.mock import MagicMock

# We test with in-memory SQLite
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from models.db_models import Base
from models.game_models import (
    GameWrestlerDB, WrestlerStatsDB, WrestlerBackstoryDB,
    GimmickHistoryDB, LifeEventDB, WrestlerRelationshipDB,
    GameFederationDB, GameNarrativeLogDB, WorldDB,
)


@pytest.fixture
async def db_session():
    """Create a fresh in-memory database for each test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    yield session
    await session.close()


@pytest.fixture
async def world(db_session):
    """Create a test world."""
    w = WorldDB(
        id="world1",
        name="Test World",
        current_game_date="2026-03-01",
        current_tick=1,
    )
    db_session.add(w)
    await db_session.flush()
    return w


@pytest.fixture
async def federation(db_session, world):
    """Create a test federation."""
    fed = GameFederationDB(
        id="fed1",
        world_id=world.id,
        name="Test Wrestling Federation",
        short_name="TWF",
        kayfabe_strictness=50,
        allows_worked_shoots=True,
        social_media_policy="guided",
    )
    db_session.add(fed)
    await db_session.flush()
    return fed


@pytest.fixture
async def wrestler(db_session, world):
    """Create a test wrestler."""
    w = GameWrestlerDB(
        id="w1",
        world_id=world.id,
        name="Thunder McSlam",
        real_name="John Smith",
        gimmick="A powerhouse brawler",
        alignment="face",
        popularity=60,
        morale=70,
        age=28,
        hometown="Dallas, TX",
        catchphrase="Feel the thunder!",
        finisher_name="Thunder Driver",
        finisher_type="power",
        personality_traits={"aggression": 70, "charisma_style": "intense"},
        kayfabe_commitment=60,
        character_depth=40,
    )
    db_session.add(w)
    stats = WrestlerStatsDB(
        wrestler_id=w.id,
        power=75, speed=50, technical=40, aerial=30,
        brawling=80, submission=30, stamina=70, toughness=75,
        charisma=65, mic_skill=55, psychology=50, selling=45,
    )
    db_session.add(stats)
    await db_session.flush()
    return w


@pytest.fixture
async def wrestler2(db_session, world):
    """Create a second test wrestler."""
    w = GameWrestlerDB(
        id="w2",
        world_id=world.id,
        name="Dark Phantom",
        real_name="Mike Jones",
        gimmick="A mysterious heel",
        alignment="heel",
        popularity=55,
        morale=65,
        age=30,
        hometown="Chicago, IL",
        kayfabe_commitment=80,
        character_depth=50,
    )
    db_session.add(w)
    stats = WrestlerStatsDB(
        wrestler_id=w.id,
        power=60, speed=65, technical=70, aerial=40,
        brawling=50, submission=60, stamina=65, toughness=60,
        charisma=70, mic_skill=75, psychology=65, selling=60,
    )
    db_session.add(stats)
    await db_session.flush()
    return w


# ===================================================================
# Backstory tests
# ===================================================================

class TestBackstoryGeneration:
    async def test_generate_backstory(self, db_session, wrestler):
        from game_service.persona_service import generate_backstory
        backstory = await generate_backstory(db_session, wrestler)

        assert backstory is not None
        assert backstory.wrestler_id == wrestler.id
        assert backstory.origin_story is not None
        assert len(backstory.origin_story) > 10
        assert backstory.family_situation in [
            "single", "married", "married_with_kids", "divorced",
            "divorced_with_kids", "long_term_relationship",
            "estranged_family", "close_family",
        ]
        assert backstory.wrestling_motivation is not None
        assert backstory.real_personality is not None
        assert "temperament" in backstory.real_personality
        assert "ambition" in backstory.real_personality
        assert 0 <= backstory.personal_life_stability <= 100

    async def test_backstory_persists(self, db_session, wrestler):
        from game_service.persona_service import generate_backstory
        await generate_backstory(db_session, wrestler)
        await db_session.flush()

        loaded = (await db_session.scalars(select(WrestlerBackstoryDB).where(WrestlerBackstoryDB.wrestler_id == wrestler.id))).first()
        assert loaded is not None
        assert loaded.origin_story is not None


# ===================================================================
# Gimmick tests
# ===================================================================

class TestGimmickGeneration:
    async def test_generate_initial_gimmick(self, db_session, wrestler):
        from game_service.persona_service import generate_initial_gimmick
        gimmick = await generate_initial_gimmick(db_session, wrestler, "2026-03-01")

        assert gimmick is not None
        assert gimmick.wrestler_id == wrestler.id
        assert gimmick.is_active is True
        assert gimmick.archetype in [
            "monster_heel", "underdog_face", "cocky_technician",
            "silent_assassin", "cult_leader", "comedy_act",
            "anti_hero", "legacy", "patriot", "daredevil",
        ]
        assert gimmick.staleness == 0
        assert gimmick.depth_score > 0
        assert gimmick.voice_style is not None

    async def test_gimmick_staleness_increases(self, db_session, wrestler):
        from game_service.persona_service import (
            generate_initial_gimmick, tick_gimmick_staleness,
        )
        gimmick = await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        initial_staleness = gimmick.staleness

        await tick_gimmick_staleness(db_session, wrestler, "2026-03-08")
        assert gimmick.staleness >= initial_staleness

    async def test_repackaging_pressure(self, db_session, wrestler):
        from game_service.persona_service import (
            generate_initial_gimmick, check_repackaging_pressure,
        )
        gimmick = await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        gimmick.staleness = 80
        gimmick.effectiveness = 20
        gimmick.fan_investment = 10

        pressure = await check_repackaging_pressure(db_session, wrestler)
        assert pressure["pressure"] >= 60
        assert pressure["reason"] != "none"

    async def test_execute_gimmick_change(self, db_session, wrestler):
        from game_service.persona_service import (
            generate_initial_gimmick, execute_gimmick_change,
        )
        old_gimmick = await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        old_archetype = old_gimmick.archetype

        new_gimmick = await execute_gimmick_change(
            db_session, wrestler, "2026-06-01", "stale_gimmick",
        )

        assert old_gimmick.is_active is False
        assert old_gimmick.end_date == "2026-06-01"
        assert new_gimmick.is_active is True
        assert new_gimmick.archetype != old_archetype
        assert new_gimmick.staleness == 0
        assert wrestler.gimmick_changes >= 1

    async def test_evolve_gimmick_depth(self, db_session, wrestler):
        from game_service.persona_service import (
            generate_initial_gimmick, evolve_gimmick,
        )
        gimmick = await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        initial_depth = gimmick.depth_score

        wrestler.last_booked_date = "2026-03-08"
        await evolve_gimmick(db_session, wrestler, "2026-03-08")
        assert gimmick.depth_score >= initial_depth


# ===================================================================
# Life event tests
# ===================================================================

class TestLifeEvents:
    async def test_generate_life_event_low_probability(self, db_session, wrestler, world):
        from game_service.persona_service import generate_backstory, generate_life_event
        await generate_backstory(db_session, wrestler)

        # With 3% chance, most calls return None
        results = [
            await generate_life_event(db_session, wrestler.id, world.id, "2026-03-01")
            for _ in range(20)
        ]
        none_count = sum(1 for r in results if r is None)
        assert none_count > 10  # Most should be None

    async def test_generate_life_event_forced(self, db_session, wrestler, world):
        from game_service.persona_service import generate_backstory
        await generate_backstory(db_session, wrestler)

        # Directly seed a life event
        event = LifeEventDB(
            wrestler_id=wrestler.id,
            world_id=world.id,
            game_date="2026-03-01",
            event_type="marriage",
            description="Thunder McSlam got married.",
            severity=4,
            is_public=True,
            morale_impact=15,
            performance_impact=0,
            storyline_potential=False,
        )
        db_session.add(event)
        await db_session.flush()

        loaded = (await db_session.scalars(select(LifeEventDB).where(LifeEventDB.wrestler_id == wrestler.id))).first()
        assert loaded is not None
        assert loaded.event_type == "marriage"

    async def test_process_life_event_effects(self, db_session, wrestler, world):
        from game_service.persona_service import (
            generate_backstory, process_life_event_effects,
        )
        await generate_backstory(db_session, wrestler)
        initial_morale = wrestler.morale

        event = LifeEventDB(
            wrestler_id=wrestler.id,
            world_id=world.id,
            game_date="2026-03-01",
            event_type="death_in_family",
            description="Lost a family member.",
            severity=9,
            morale_impact=-25,
            performance_impact=-10,
            is_active=True,
        )
        db_session.add(event)
        await db_session.flush()

        await process_life_event_effects(db_session, event)
        assert wrestler.morale < initial_morale


# ===================================================================
# Social media tests
# ===================================================================

class TestSocialMedia:
    async def test_generate_social_post(self, db_session, wrestler, world):
        from game_service.social_media_service import generate_social_post
        post = await generate_social_post(db_session, wrestler.id, world.id, "2026-03-01")

        assert post is not None
        assert post.wrestler_id == wrestler.id
        assert post.content is not None
        assert len(post.content) > 0
        assert post.post_type in ["kayfabe", "shoot", "worked_shoot", "personal"]
        assert post.platform in ["twitter", "instagram", "tiktok", "youtube"]
        assert 0 <= post.engagement_score <= 100

    async def test_feud_exchange(self, db_session, wrestler, wrestler2, world):
        from game_service.social_media_service import generate_feud_exchange
        posts = await generate_feud_exchange(
            db_session, wrestler.id, wrestler2.id, world.id, "2026-03-01",
        )

        assert len(posts) == 2
        assert posts[0].wrestler_id == wrestler.id
        assert posts[1].wrestler_id == wrestler2.id
        assert posts[0].target_wrestler_id == wrestler2.id
        assert posts[1].target_wrestler_id == wrestler.id

    def test_viral_moment_detection(self):
        from game_service.social_media_service import check_viral_moment
        # High-controversy post should have higher viral chance
        post = MagicMock()
        post.controversy_level = 80
        post.engagement_score = 90
        post.post_type = "worked_shoot"
        post.kayfabe_break_level = 70

        # Run many times — should go viral at least once
        random.seed(42)
        results = [check_viral_moment(post) for _ in range(100)]
        assert any(results)


# ===================================================================
# Persona-aware promo tests
# ===================================================================

class TestPersonaPromos:
    async def test_promo_with_gimmick(self, db_session, wrestler, world):
        from game_service.persona_service import generate_initial_gimmick
        from game_service.promo_service import generate_promo

        await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        promo = await generate_promo(
            db_session, world.id, wrestler.id,
            game_date="2026-03-01",
        )

        assert promo is not None
        assert promo.content is not None
        assert len(promo.content) > 10
        assert promo.quality_rating >= 0.5

    async def test_promo_falls_back_without_gimmick(self, db_session, wrestler, world):
        from game_service.promo_service import generate_promo
        # No gimmick data — should use legacy templates
        promo = await generate_promo(
            db_session, world.id, wrestler.id,
            game_date="2026-03-01",
        )

        assert promo is not None
        assert promo.content is not None

    async def test_promo_with_target(self, db_session, wrestler, wrestler2, world):
        from game_service.persona_service import generate_initial_gimmick
        from game_service.promo_service import generate_promo

        await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        promo = await generate_promo(
            db_session, world.id, wrestler.id,
            target_wrestler_id=wrestler2.id,
            game_date="2026-03-01",
        )

        assert promo is not None
        assert promo.target_wrestler_id == wrestler2.id

    async def test_promo_quality_improved_by_gimmick_depth(self, db_session, wrestler, world):
        from game_service.persona_service import generate_initial_gimmick
        from game_service.promo_service import generate_promo

        gimmick = await generate_initial_gimmick(db_session, wrestler, "2026-03-01")
        gimmick.depth_score = 90
        gimmick.effectiveness = 85

        # Generate many promos and check average quality
        random.seed(42)
        qualities = []
        for _ in range(20):
            promo = await generate_promo(
                db_session, world.id, wrestler.id,
                game_date="2026-03-01",
            )
            qualities.append(promo.quality_rating)

        avg_quality = sum(qualities) / len(qualities)
        assert avg_quality > 2.0  # Should be above average with deep gimmick


# ===================================================================
# Collision detection tests
# ===================================================================

class TestCollisionDetection:
    async def test_world_collisions_match_point_reads_in_order(self, db_session, world, wrestler, wrestler2):
        from game_service.persona_service import detect_collision_events, detect_world_collision_events

        inactive = GameWrestlerDB(world_id=world.id, name="Retired wrestler", is_active=False)
        db_session.add(inactive)
        await db_session.flush()
        # Insert the second-endpoint relation first so a naive grouping can reorder the rolls.
        db_session.add_all([
            WrestlerRelationshipDB(
                world_id=world.id, wrestler1_id=inactive.id, wrestler2_id=wrestler.id,
                real_relationship="friends", kayfabe_alignment="rivals",
            ),
            WrestlerRelationshipDB(
                world_id=world.id, wrestler1_id=wrestler.id, wrestler2_id=wrestler2.id,
                real_relationship="enemies", kayfabe_alignment="tag_partners",
            ),
        ])
        await db_session.flush()

        expected = [
            (w, collision)
            for w in [wrestler, wrestler2]
            for collision in await detect_collision_events(db_session, w, "2026-03-06")
        ]
        assert len(expected) == 3
        assert list(await detect_world_collision_events(db_session, world.id)) == expected

    async def test_world_collision_reads_do_not_scale_with_roster_size(self, db_session, world):
        from game_service.persona_service import detect_world_collision_events

        db_session.add_all(
            GameWrestlerDB(world_id=world.id, name=f"Wrestler {i}") for i in range(30)
        )
        await db_session.flush()
        statements = []

        @event.listens_for(db_session.get_bind(), "before_cursor_execute")
        def count_sql(*_):
            statements.append(1)

        assert not list(await detect_world_collision_events(db_session, world.id))
        assert len(statements) == 4

    async def test_crisis_during_push(self, db_session, wrestler, world):
        from game_service.persona_service import (
            generate_backstory, detect_collision_events,
        )
        await generate_backstory(db_session, wrestler)
        wrestler.popularity = 80

        event = LifeEventDB(
            wrestler_id=wrestler.id, world_id=world.id,
            game_date="2026-03-01", event_type="death_in_family",
            description="Lost family member", severity=9,
            is_active=True, morale_impact=-25, performance_impact=-10,
        )
        db_session.add(event)
        await db_session.flush()

        collisions = await detect_collision_events(db_session, wrestler, "2026-03-01")
        types = [c["type"] for c in collisions]
        assert "crisis_during_push" in types

    async def test_friends_as_rivals(self, db_session, wrestler, wrestler2, world):
        from game_service.persona_service import detect_collision_events

        rel = WrestlerRelationshipDB(
            world_id=world.id,
            wrestler1_id=wrestler.id,
            wrestler2_id=wrestler2.id,
            real_relationship="friends",
            kayfabe_alignment="rivals",
        )
        db_session.add(rel)
        await db_session.flush()

        collisions = await detect_collision_events(db_session, wrestler, "2026-03-01")
        types = [c["type"] for c in collisions]
        assert "friends_as_rivals" in types

    async def test_facade_cracking(self, db_session, wrestler, world):
        from game_service.persona_service import (
            generate_backstory, detect_collision_events,
        )
        backstory = await generate_backstory(db_session, wrestler)
        backstory.personal_life_stability = 20
        wrestler.kayfabe_commitment = 85

        collisions = await detect_collision_events(db_session, wrestler, "2026-03-01")
        types = [c["type"] for c in collisions]
        assert "facade_cracking" in types


async def test_friday_persona_sees_lazy_backstories_and_new_events(db_session, world, wrestler, wrestler2, monkeypatch):
    from game_service import persona_service
    from game_service.world_ticker import WorldTicker

    db_session.autoflush = False
    friday = "2026-03-06"
    wrestler.popularity = 80
    wrestler.morale = 0
    await persona_service.generate_initial_gimmick(db_session, wrestler, "2026-03-01")
    earlier_event = LifeEventDB(
        world_id=world.id, wrestler_id=wrestler.id, game_date="2026-03-01",
        event_type="personal_achievement", description="A career milestone",
        severity=3, morale_impact=20,
    )
    other_world = WorldDB(name="Other world")
    db_session.add_all([earlier_event, other_world])
    await db_session.flush()
    outsider = GameWrestlerDB(world_id=other_world.id, name="Other-world wrestler")
    db_session.add(outsider)
    await db_session.flush()

    # Force a severe event on the wrestler who already has a gimmick.
    monkeypatch.setattr(random, "random", lambda: 0.0)
    monkeypatch.setattr(random, "choices", lambda population, **_: [
        "death_in_family" if "death_in_family" in population else population[0]
    ])
    generate_backstory = persona_service.generate_backstory
    initial_stability = {}

    async def record_backstory(db, w):
        row = await generate_backstory(db, w)
        initial_stability[w.id] = row.personal_life_stability
        return row

    monkeypatch.setattr(persona_service, "generate_backstory", record_backstory)
    ticker = WorldTicker(db_session, world.id)
    await ticker._persona_tick(friday)
    await db_session.flush()

    backstories = {row.wrestler_id: row for row in await db_session.scalars(select(WrestlerBackstoryDB))}
    assert list(initial_stability) == [wrestler.id, wrestler2.id]
    assert set(backstories) == {wrestler.id, wrestler2.id}
    assert backstories[wrestler.id].personal_life_stability == initial_stability[wrestler.id] + 2 - 9
    assert backstories[wrestler.id].personal_struggles == ["grief"]
    assert backstories[wrestler2.id].personal_life_stability == initial_stability[wrestler2.id]
    assert earlier_event.is_active is False
    assert wrestler.morale == 0  # The earlier boost is applied before (not after) the new hit.
    assert (await db_session.scalars(select(LifeEventDB).filter_by(is_active=True))).one().wrestler_id == wrestler.id
    assert (await db_session.scalars(select(GimmickHistoryDB).filter_by(wrestler_id=wrestler2.id))).one().start_date == friday
    collision = (await db_session.scalars(select(GameNarrativeLogDB).filter_by(event_type="persona_collision"))).one()
    assert collision.involved_entities == [wrestler.id]
    assert collision.description in ticker.events


# ===================================================================
# Migration tests
# ===================================================================

class TestMigration:
    async def test_migrate_existing_wrestlers(self, db_session, wrestler, world):
        from game_service.persona_service import migrate_existing_wrestlers

        count = await migrate_existing_wrestlers(db_session, world.id)
        assert count >= 1

        backstory = (await db_session.scalars(select(WrestlerBackstoryDB).where(WrestlerBackstoryDB.wrestler_id == wrestler.id))).first()
        assert backstory is not None

        gimmick = (await db_session.scalars(select(GimmickHistoryDB).where(GimmickHistoryDB.wrestler_id == wrestler.id, GimmickHistoryDB.is_active))).first()
        assert gimmick is not None

    async def test_migrate_is_idempotent(self, db_session, wrestler, world):
        from game_service.persona_service import migrate_existing_wrestlers

        await migrate_existing_wrestlers(db_session, world.id)
        count2 = await migrate_existing_wrestlers(db_session, world.id)
        assert count2 == 0  # Already migrated


# ===================================================================
# Kayfabe storyline tests
# ===================================================================

class TestKayfabeSpectrum:
    async def test_create_storyline_with_kayfabe_level(self, db_session, world, federation, wrestler, wrestler2):
        from game_service.storyline_service import create_storyline

        sl = await create_storyline(
            db_session, world.id, federation.id,
            [wrestler.id, wrestler2.id],
            storyline_type="feud",
            game_date="2026-03-01",
            kayfabe_level=30,
        )
        assert sl.kayfabe_level == 30

    async def test_default_kayfabe_level(self, db_session, world, federation, wrestler, wrestler2):
        from game_service.storyline_service import create_storyline

        sl = await create_storyline(
            db_session, world.id, federation.id,
            [wrestler.id, wrestler2.id],
            game_date="2026-03-01",
        )
        assert sl.kayfabe_level == 100  # Default pure kayfabe
