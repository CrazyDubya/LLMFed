"""Daily social post lookups should not scale with the number of posters."""
from sqlalchemy.ext.asyncio import create_async_engine
import random
import pytest
from sqlalchemy import event, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.db_models import Base
from models.game_models import (
    GameWrestlerDB, SocialMediaPostDB, GameFederationDB, ContractDB,
    WrestlerBackstoryDB, GimmickHistoryDB,
)
from game_service import social_media_service as social


@pytest.mark.parametrize('count', [0, 1, 12])
async def test_daily_post_select_budget(monkeypatch, count):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    monkeypatch.delenv('LLMFED_USE_LLM', raising=False)
    monkeypatch.setattr(social.random, 'random', lambda: 0.0)
    monkeypatch.setattr(social, 'check_viral_moment', lambda post: False)
    async with AsyncSession(engine) as db:
        db.add_all([GameWrestlerDB(id=f'w{i}', world_id='world', name=f'Wrestler {i}',
                                  popularity=50, is_active=True) for i in range(count)])
        await db.commit()
        selects = []

        def record(conn, cursor, statement, *args):
            if statement.startswith('SELECT'):
                selects.append(statement)

        event.listen(engine._proxied, 'before_cursor_execute', record)
        await social.tick_social_media(db, 'world', '2026-01-01')
        event.remove(engine._proxied, 'before_cursor_execute', record)
        assert len(selects) <= 6
        posts = list((await db.scalars(select(SocialMediaPostDB))).all())
        assert len(posts) == count
        assert all(post.post_type == 'kayfabe' for post in posts)
    await engine.dispose()


async def test_missing_wrestler_returns_none():
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine) as db:
        assert await social.generate_social_post(db, 'missing', 'world', '2026-01-01') is None
        assert (await db.scalar(select(func.count()).select_from(SocialMediaPostDB)) or 0) == 0
    await engine.dispose()


@pytest.mark.parametrize('policy,allows_worked_shoots', [
    ('strict_kayfabe', True), ('guided', True), ('guided', False),
])
async def test_daily_posts_match_standalone_generation(monkeypatch, policy, allows_worked_shoots):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    monkeypatch.delenv('LLMFED_USE_LLM', raising=False)
    monkeypatch.setattr(social, 'check_viral_moment', lambda post: False)
    async with AsyncSession(engine) as db:
        fed = GameFederationDB(id='fed', world_id='world', name='Fed',
                               social_media_policy=policy, allows_worked_shoots=allows_worked_shoots)
        db.add(fed)
        for i in range(100):
            wid = f'w{i}'
            db.add(GameWrestlerDB(id=wid, world_id='world', name=wid, popularity=80,
                                 alignment='heel', hometown='Home', kayfabe_commitment=10))
            db.add(ContractDB(world_id='world', wrestler_id=wid, federation_id='fed',
                              start_date='2026-01-01'))
            db.add(WrestlerBackstoryDB(wrestler_id=wid, real_personality={'media_savvy': 90}))
            db.add(GimmickHistoryDB(wrestler_id=wid, gimmick_name='Persona', is_active=True))
        await db.commit()
        initial_rng = random.getstate()
        try:
            random.seed(42)
            for wrestler in list((await db.scalars(select(GameWrestlerDB))).all()):
                if random.random() < 0.13:
                    await social.generate_social_post(db, wrestler.id, 'world', '2026-01-01')
            expected_rng = random.getstate()
            columns = [c.name for c in SocialMediaPostDB.__table__.columns
                       if c.name not in ('id', 'created_at')]

            async def outputs():
                return [tuple(getattr(post, c) for c in columns)
                        for post in list((await db.scalars(select(SocialMediaPostDB))).all())]

            expected = await outputs()
            (await db.execute(delete(SocialMediaPostDB).execution_options(synchronize_session=False))).rowcount
            random.seed(42)
            await social.tick_social_media(db, 'world', '2026-01-01')
            assert await outputs() == expected
            assert random.getstate() == expected_rng
        finally:
            random.setstate(initial_rng)
    await engine.dispose()
