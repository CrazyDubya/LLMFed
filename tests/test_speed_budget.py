"""A budget for how much database work a day of the game may do.

The world is seeded, so the count is the same on every machine. If this fails,
something new runs a query per wrestler or per match: batch it. When a feature
honestly needs more, raise the budget in the same pull request and say why.
"""

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.db_models import Base

DAYS = 28
# Statements per day over the first four weeks of world seed 42, savepoints left out.
PER_DAY = 310


def test_a_day_stays_inside_its_database_budget():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False)()
    try:
        world = create_world(db, "Speed budget", world_config={"seed": 42})
        count = 0

        def tally(conn, cursor, statement, *_):
            nonlocal count
            count += not statement.startswith(("SAVEPOINT", "RELEASE"))

        event.listen(engine, "before_cursor_execute", tally)
        WorldTicker(db, world.id).tick(DAYS)
    finally:
        db.close()
        engine.dispose()
    assert count / DAYS <= PER_DAY, f"{count / DAYS:.0f} statements a day, over the budget of {PER_DAY}"
    if count / DAYS < PER_DAY * 0.6:
        pytest.fail(f"{count / DAYS:.0f} statements a day: well under budget, so lower PER_DAY to lock the gain in")


def test_the_repeat_match_check_is_two_queries_however_many_matches_ran(small):
    from core_engine import crowd

    small.fed("home")
    for wid in "abc":
        small.wrestler(wid, fed="home")
    small.show("s", "home", is_completed=True)
    for i in range(30):
        small.match(f"m{i}", ["a"], ["b"] if i < 3 else ["c"], show="s", position=i + 1)
    small.match("three", ["a"], ["b", "c"], show="s", position=40, match_type="triple_threat")
    now = small.match("now", ["a"], ["b"], show="s", position=41)

    seen = []
    event.listen(small.db.get_bind(), "before_cursor_execute", lambda *a: seen.append(a[2]))
    assert crowd.repeat_count(small.db, now, ["b", "a"], "2026-03-02") == 3
    assert len(seen) == 2  # their earlier matches, then which of those were lately
