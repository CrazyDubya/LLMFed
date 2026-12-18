"""Quarter-hour ratings: viewers segment by segment on a TV show."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from game_service import quarter_hours
from models.db_models import Base
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)
from models.game_schemas import ShowResponse


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    await session.close()


async def _show(db, ratings, *, tv_rating=2.0, reactions=None, popularity=50, show_type="weekly"):
    db.add(WorldDB(id="w1", name="W", current_game_date="2026-03-01"))
    db.add(GameFederationDB(id="f1", world_id="w1", name="Fed", short_name="FED"))
    show = ShowDB(world_id="w1", federation_id="f1", name="Mayhem", show_type=show_type,
                  game_date="2026-03-01", tv_rating=tv_rating, is_completed=True)
    db.add(show)
    await db.flush()
    segments, people = [], []
    for i, rating in enumerate(ratings):
        a = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=f"A{i}", popularity=popularity)
        b = GameWrestlerDB(id=str(uuid.uuid4())[:8], world_id="w1", name=f"B{i}", popularity=popularity)
        match = MatchDB(world_id="w1", is_completed=True, match_rating=rating)
        db.add_all([a, b, match])
        await db.flush()
        db.add_all([MatchParticipantDB(match_id=match.id, wrestler_id=a.id, role="competitor"),
                    MatchParticipantDB(match_id=match.id, wrestler_id=b.id, role="competitor")])
        seg = ShowSegmentDB(show_id=show.id, position=i + 1, segment_type="match", match_id=match.id,
                            rating=rating, is_completed=True, planned_duration_minutes=15,
                            crowd_reaction=(reactions or {}).get(i, "mixed"))
        db.add(seg)
        segments.append(seg)
        people.append((a, b))
    await db.flush()
    return show, segments, people


async def test_chart_ends_on_the_tv_rating_and_marks_best_and_worst(db):
    show, segments, people = await _show(db, [3.0, 1.5, 4.5], reactions={1: "silence", 2: "pop"})
    events = []
    await quarter_hours.apply(db, show, segments, events)
    rows = show.quarter_hours
    assert [r["label"] for r in rows] == ["A0 vs B0", "A1 vs B1", "A2 vs B2"]
    assert rows[-1]["viewers"] == 2_000_000
    assert [r["minute"] for r in rows] == [0, 15, 30]
    assert rows[1]["mark"] == "lost_most" and rows[1]["delta"] < 0
    assert rows[2]["mark"] == "gained_most" and rows[2]["delta"] > 0
    # The main event's stars gain a point; the segment that lost viewers costs a point.
    assert people[2][0].popularity == 51 and people[1][0].popularity == 49
    assert people[0][0].popularity == 50
    assert any("drew the most viewers" in e for e in events)
    ShowResponse.model_validate(show)  # the chart fits the response


async def test_no_chart_without_a_tv_rating(db):
    show, segments, _ = await _show(db, [3.0, 3.5], tv_rating=None, show_type="ppv")
    await quarter_hours.apply(db, show, segments, [])
    assert show.quarter_hours is None


async def test_stars_hold_an_audience_that_unknowns_lose(db):
    show, segments, _ = await _show(db, [3.0])
    seg = segments[0]
    assert quarter_hours.swing(seg, 85, 1, 3) > quarter_hours.swing(seg, 20, 1, 3)
    seg.rating = 5.0
    seg.crowd_reaction = "pop"
    assert quarter_hours.swing(seg, 95, 2, 3) == quarter_hours.MAX_SWING


async def test_a_small_swing_leaves_popularity_alone(db):
    show, segments, people = await _show(db, [3.0, 3.0])
    await quarter_hours.apply(db, show, segments, [])
    marked = [r for r in show.quarter_hours if r.get("mark")]
    assert marked  # the main event still gains a little
    assert all(abs(r["change"]) < quarter_hours.MIN_SWING_FOR_NUDGE or r["mark"] for r in show.quarter_hours)
    assert people[0][0].popularity == 50
