"""Memory and branch fixes from the Phase 3 code review."""

from sqlalchemy.ext.asyncio import create_async_engine
import zlib

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from game_service import memory_prompt, memory_service, snapshot_service
from models import ids
from models.game_models import (
    Base,
    ChampionshipHistoryDB,
    GameFederationDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
)
from models.memory_models import MEMORY_TIER_MONTH
from tests.test_memory_service import _world


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _bout(db, world, day, sides, winners, *, title=None, match_type="singles"):
    """A completed match. ``sides`` is a list of teams (lists of wrestlers)."""
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).first()
    show = ShowDB(world_id=world.id, federation_id=fed.id, name=f"Show {day}", game_date=day, is_completed=True)
    db.add(show)
    match = MatchDB(world_id=world.id, is_completed=True, match_rating=3.0, finish_type="pinfall",
                    winner_id=winners[0].id, match_type=match_type,
                    is_title_match=title is not None, championship_id=title.id if title else None)
    db.add(match)
    await db.flush()
    db.add(ShowSegmentDB(show_id=show.id, position=1, segment_type="match", match_id=match.id))
    win_ids = {w.id for w in winners}
    tagged = any(len(side) > 1 for side in sides)
    for team, side in enumerate(sides):
        for w in side:
            db.add(MatchParticipantDB(match_id=match.id, wrestler_id=w.id, role="competitor",
                                      team=team if tagged else None, is_winner=w.id in win_ids))
    await db.flush()
    return match


async def _four(db):
    world, _fed, three, title = await _world(db)
    taken = {w.id for w in three}
    extra = ((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id, GameWrestlerDB.id.notin_(taken)).order_by(GameWrestlerDB.name))).first())
    return world, [*three, extra], title


async def test_a_multi_way_loser_lost_to_the_winner_not_the_other_losers(db):
    world, (a, b, c, _d), _title = await _four(db)
    world.current_game_date = "2028-04-20"
    await _bout(db, world, "2028-04-10", [[a], [b], [c]], [a], match_type="triple_threat")
    await db.commit()

    text = " ".join(await memory_prompt.memory_parts(db, b))
    assert f"2028-04-10: you lost to {a.name}; {c.name} also took part." in text
    record = await memory_prompt._record(db, b.id)
    assert (record.h2h[a.id].wins, record.h2h[a.id].losses) == (0, 1)
    assert (record.h2h[c.id].matches, record.h2h[c.id].wins, record.h2h[c.id].losses) == (1, 0, 0)
    winner = await memory_prompt._record(db, a.id)
    assert winner.h2h[b.id].wins == winner.h2h[c.id].wins == 1


async def test_month_facts_count_a_multi_way_loss_only_against_the_winner(db):
    world, (a, b, c, _d), _title = await _four(db)
    await _bout(db, world, "2027-03-02", [[a], [b], [c]], [a], match_type="triple_threat")
    await db.commit()

    facts = await memory_service.gather_facts(db, world.id, "2027-03-01", "2027-03-31", MEMORY_TIER_MONTH)
    against = {o["id"]: o for o in facts[b.id]["opponents"]}
    assert (against[a.id]["wins"], against[a.id]["losses"]) == (0, 1)
    assert (against[c.id]["matches"], against[c.id]["wins"], against[c.id]["losses"]) == (1, 0, 0)
    assert facts[b.id]["record"]["losses"] == 1


async def test_only_the_champion_defends_in_a_tag_title_match(db):
    world, (a, b, c, d), title = await _four(db)
    db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=a.id, reign_start="2027-01-05",
                                 how_won="pinfall"))
    await _bout(db, world, "2027-03-09", [[a, b], [c, d]], [a, b], title=title, match_type="tag_team")
    await db.commit()

    facts = await memory_service.gather_facts(db, world.id, "2027-03-01", "2027-03-31", MEMORY_TIER_MONTH)
    assert facts[a.id]["title_defenses"] == 1
    assert facts[b.id]["title_defenses"] == 0


async def test_winning_the_title_is_not_a_defense_and_losing_it_ends_them(db):
    world, (a, b, _c, _d), title = await _four(db)
    await _bout(db, world, "2027-03-02", [[a], [b]], [a], title=title)
    db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=a.id, reign_start="2027-03-02",
                                 reign_end="2027-03-23", how_won="pinfall"))
    await _bout(db, world, "2027-03-09", [[a], [b]], [a], title=title)
    await _bout(db, world, "2027-03-23", [[a], [b]], [b], title=title)
    db.add(ChampionshipHistoryDB(championship_id=title.id, wrestler_id=b.id, reign_start="2027-03-23",
                                 how_won="pinfall"))
    await db.commit()

    facts = await memory_service.gather_facts(db, world.id, "2027-03-01", "2027-03-31", MEMORY_TIER_MONTH)
    assert facts[a.id]["title_defenses"] == 1
    assert facts[b.id]["title_defenses"] == 0
    assert [t["date"] for t in facts[a.id]["titles_won"]] == ["2027-03-02"]
    assert [t["date"] for t in facts[a.id]["titles_lost"]] == ["2027-03-23"]


def test_a_clashing_seeded_federation_id_keeps_its_show_day():
    world_id = "11111111-2222-4333-8444-555555555555"
    with ids.id_stream(world_id, 7):
        seeded = ids.new_id()
    assert ids.is_world_id(seeded)
    for _ in range(20):
        minted = snapshot_service._mint_federation_id(seeded, {seeded})
        assert zlib.crc32(minted.encode()) % 7 == zlib.crc32(ids.stable_key(seeded).encode()) % 7
