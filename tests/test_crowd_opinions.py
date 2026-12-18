"""The crowd reads popularity, hometowns and repeat matchups."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from models.db_models import Base
from models.game_models import (
    WorldDB, GameFederationDB, GameWrestlerDB, WrestlerStatsDB, MatchDB, MatchParticipantDB,
    ShowDB, ShowSegmentDB,
)
from core_engine import crowd


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    session.add(WorldDB(id="w1", name="W", current_game_date="2026-03-01", current_tick=5))
    session.add(GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED", is_npc=True,
                                 prestige=50, budget=1000, is_active=True))
    await session.flush()
    yield session
    await session.close()


async def _w(db, name, popularity=50, alignment="face", hometown=None):
    w = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=name, popularity=popularity,
                       alignment=alignment, hometown=hometown, morale=70, condition=100, win_streak=0)
    db.add(w)
    await db.flush()
    db.add(WrestlerStatsDB(wrestler_id=w.id))
    await db.flush()
    return w


async def _match(db, a, b, *, date="2026-03-01", region=None, venue=None, main=False, completed=False,
           title=False):
    show = ShowDB(world_id="w1", federation_id="f1", name=f"Show {date}", game_date=date,
                  region=region, venue=venue)
    db.add(show)
    await db.flush()
    m = MatchDB(world_id="w1", is_completed=completed, is_title_match=title, winner_id=a.id)
    db.add(m)
    await db.flush()
    if not main:
        filler = MatchDB(world_id="w1")
        db.add(filler)
        await db.flush()
        db.add(ShowSegmentDB(show_id=show.id, match_id=filler.id, position=2, segment_type="match"))
    db.add(ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match"))
    db.add_all([MatchParticipantDB(match_id=m.id, wrestler_id=a.id, role="competitor"),
                MatchParticipantDB(match_id=m.id, wrestler_id=b.id, role="competitor")])
    await db.flush()
    return m, show


def test_home_region_from_a_us_hometown():
    assert crowd.home_region("Chicago, IL") == "Midwest"
    assert crowd.home_region("Brooklyn, NY") == "Northeast"
    assert crowd.home_region("Tokyo, Japan") == "International"
    assert crowd.home_region(None) is None


async def test_hometown_wrestler_gets_a_pop_even_as_a_heel(db):
    a = await _w(db, "Local", alignment="heel", hometown="Chicago, IL")
    b = await _w(db, "Visitor")
    m, show = await _match(db, a, b, region="Midwest")
    read = await crowd.read(db, m, [a, b], show, is_main_event=False, game_date="2026-03-01")
    assert read.hometown_ids == [a.id]
    assert read.reaction == "pop"
    assert read.heat_delta == 10 and read.rating_delta == 0.1


async def test_popular_heel_draws_heat(db):
    a = await _w(db, "Villain", popularity=80, alignment="heel")
    b = await _w(db, "Mid")
    m, show = await _match(db, a, b)
    read = await crowd.read(db, m, [a, b], show, is_main_event=False, game_date="2026-03-01")
    assert read.reaction == "heat"
    assert read.heat_delta == 6


async def test_third_meeting_in_a_month_bores_the_crowd(db):
    a, b = await _w(db, "A"), await _w(db, "B")
    await _match(db, a, b, date="2026-02-10", completed=True)
    await _match(db, a, b, date="2026-02-20", completed=True)
    m, show = await _match(db, a, b)
    read = await crowd.read(db, m, [a, b], show, is_main_event=False, game_date="2026-03-01")
    assert read.repeat_count == 2
    assert read.reaction == "silence"
    assert read.rating_delta == -0.15


async def test_old_meetings_do_not_count(db):
    a, b = await _w(db, "A"), await _w(db, "B")
    await _match(db, a, b, date="2026-01-01", completed=True)
    await _match(db, a, b, date="2026-01-05", completed=True)
    m, show = await _match(db, a, b)
    assert (await crowd.read(db, m, [a, b], show, is_main_event=False, game_date="2026-03-01")).repeat_count == 0


async def test_crowd_rejects_an_unpopular_face_in_the_main_event(db):
    a = await _w(db, "Pushed", popularity=25)
    b = await _w(db, "Heel", alignment="heel")
    m, show = await _match(db, a, b, main=True)
    read = await crowd.read(db, m, [a, b], show, is_main_event=True, game_date="2026-03-01")
    assert read.reaction == "rejected" and read.rejected_id == a.id
    await crowd.apply_rejection(db, read)
    assert a.popularity == 22 and a.alignment_momentum == -10


async def test_same_face_in_the_midcard_is_not_rejected(db):
    a = await _w(db, "Pushed", popularity=25)
    b = await _w(db, "Heel", alignment="heel")
    m, show = await _match(db, a, b)
    assert (await crowd.read(db, m, [a, b], show, is_main_event=False, game_date="2026-03-01")).rejected_id is None


async def test_simulated_match_records_the_crowd(db):
    from core_engine.match_db_integration import simulate_match_from_db
    a = await _w(db, "Local", hometown="Chicago, IL", popularity=60)
    b = await _w(db, "Visitor")
    m, show = await _match(db, a, b, region="Midwest")
    result = await simulate_match_from_db(db, m, game_date="2026-03-01")
    assert result.crowd_read.hometown_ids == [a.id]
    assert m.notes["crowd"]["reaction"] == "pop"
    assert all("type" not in spot for spot in m.simulation_log)
