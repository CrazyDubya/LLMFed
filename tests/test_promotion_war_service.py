"""The promotion war scoreboard, called directly: weeks, unrated shows, closed promotions, head to head."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from game_service import promotion_war_service as war
from models.core_models import PlayerDB, UserDB, WorldDB
from models.db_models import Base
from models.game_models import GameFederationDB, ShowDB


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    session.add(UserDB(id="me", username="me", email="me@example.test", password_hash="x"))
    session.add(WorldDB(id="w", name="War", current_game_date="2026-03-11", is_multiplayer=True))
    await session.flush()
    session.add_all([
        GameFederationDB(id="a", world_id="w", name="Apex", market_share=40.0),
        GameFederationDB(id="n1", world_id="w", name="North", market_share=30.0),
        GameFederationDB(id="n2", world_id="w", name="South", market_share=30.0),
        GameFederationDB(id="gone", world_id="w", name="Gone", is_active=False),
    ])
    session.add(PlayerDB(user_id="me", world_id="w", player_type="promoter", federation_id="a"))
    await session.flush()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


async def _show(db, fed, date, rating, tv=None):
    db.add(ShowDB(world_id="w", federation_id=fed, name=f"{fed} {date}", game_date=date,
                  is_completed=True, overall_rating=rating, tv_rating=tv))
    await db.flush()


@pytest.mark.parametrize("day,monday", [("2026-03-09", "2026-03-09"), ("2026-03-15", "2026-03-09"),
                                        ("2026-03-16", "2026-03-16")])
def test_game_weeks_run_monday_to_sunday(day, monday):
    assert war.week_start(day) == monday


async def test_unrated_shows_and_closed_promotions_do_not_count(db):
    await _show(db, "a", "2026-03-09", None)
    await _show(db, "gone", "2026-03-02", 5.0)
    board = await war.scoreboard(db, await db.get(WorldDB, "w"), "me")
    apex = next(p for p in board["promotions"] if p["federation_id"] == "a")
    assert apex["shows"] == 0 and apex["average_rating"] is None and apex["best_show"] is None
    assert board["recent_weeks"] == []  # the only rated week was the closed promotion's
    assert "gone" not in {p["federation_id"] for p in board["promotions"]}


async def test_the_viewer_sees_which_promotion_is_theirs(db):
    board = await war.scoreboard(db, await db.get(WorldDB, "w"), "me")
    flags = {p["federation_id"]: (p["player_run"], p["is_yours"]) for p in board["promotions"]}
    assert flags == {"a": (True, True), "n1": (False, False), "n2": (False, False)}
    signed_out = await war.scoreboard(db, await db.get(WorldDB, "w"), None)
    assert not any(p["is_yours"] for p in signed_out["promotions"])


async def test_head_to_head_leaves_out_pairs_of_ai_promotions(db):
    for date in ("2026-03-02", "2026-03-09"):
        await _show(db, "a", date, 3.0)
        await _show(db, "n1", date, 3.0)
        await _show(db, "n2", date, 4.0)
    board = await war.scoreboard(db, await db.get(WorldDB, "w"), "me")
    pairs = {(row["federation_id"], row["opponent_id"]): (row["wins"], row["losses"], row["ties"])
             for row in board["head_to_head"]}
    assert pairs == {("a", "n1"): (0, 0, 2), ("a", "n2"): (0, 2, 0)}
    south = next(p for p in board["promotions"] if p["federation_id"] == "n2")
    assert south["weeks_won"] == 2
    assert [w["winner_federation_id"] for w in board["recent_weeks"]] == ["n2", "n2"]


async def test_a_tied_week_has_no_winner(db):
    await _show(db, "a", "2026-03-10", 3.5, 2.0)
    await _show(db, "n1", "2026-03-10", 3.5)
    board = await war.scoreboard(db, await db.get(WorldDB, "w"), "me", weeks=1)
    assert board["since"] == "2026-03-09"
    week = board["recent_weeks"][0]
    assert week["winner_federation_id"] is None
    assert [r["name"] for r in week["ratings"]] == ["Apex", "North"]
    apex = next(p for p in board["promotions"] if p["federation_id"] == "a")
    assert apex["average_tv_rating"] == 2.0 and apex["weeks_won"] == 0
