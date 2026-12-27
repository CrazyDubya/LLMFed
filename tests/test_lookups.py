"""Rows asked for once must always be the rows a plain query would give."""

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from game_service import lookups
from models.db_models import Base
from models.game_models import GameWrestlerDB, WorldDB, WrestlerStatsDB


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False)()
    session.add(WorldDB(id="w", name="W"))
    session.add_all([GameWrestlerDB(id=key, world_id="w", name=key.upper()) for key in "abc"])
    session.flush()
    session.add(WrestlerStatsDB(wrestler_id="a", charisma=60))
    session.commit()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def asked(db):
    seen = []
    event.listen(db.get_bind(), "before_cursor_execute", lambda *a: seen.append(a[2]))
    return seen


def test_a_row_is_read_once_and_is_the_same_object(db, asked):
    first = lookups.one(db, WrestlerStatsDB, wrestler_id="a")
    first.charisma = 70
    again = lookups.one(db, WrestlerStatsDB, wrestler_id="a")
    assert again is first and again.charisma == 70
    assert db.query(WrestlerStatsDB).filter_by(wrestler_id="a").one() is first
    assert sum("FROM wrestler_stats" in sql for sql in asked) == 2  # the lookup and this test's own query


def test_a_missing_row_is_found_once_it_exists(db):
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="b") is None
    made = WrestlerStatsDB(wrestler_id="b")
    db.add(made)
    db.flush()
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="b") is made


def test_a_deleted_row_is_gone(db):
    db.delete(lookups.one(db, WrestlerStatsDB, wrestler_id="a"))
    db.flush()
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="a") is None


def test_a_row_undone_with_its_savepoint_is_gone(db):
    step = db.begin_nested()
    db.add(WrestlerStatsDB(wrestler_id="b"))
    db.flush()
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="b") is not None
    step.rollback()
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="b") is None


def test_an_undone_savepoint_forgets_only_what_was_read_inside_it(db, asked):
    before = lookups.one(db, WrestlerStatsDB, wrestler_id="a")
    outer = db.begin_nested()
    with db.begin_nested():  # kept, then undone with the savepoint around it
        db.add(WrestlerStatsDB(wrestler_id="b"))
        db.flush()
        assert lookups.one(db, WrestlerStatsDB, wrestler_id="b") is not None
    before.charisma = 99
    db.flush()
    outer.rollback()
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="b") is None
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="a") is before and before.charisma == 60
    asked.clear()
    with pytest.raises(ValueError), db.begin_nested():
        raise ValueError
    assert lookups.one(db, WrestlerStatsDB, wrestler_id="a") is before
    assert not any("SELECT" in sql for sql in asked)


def test_by_ids_reads_only_what_the_session_does_not_have(db, asked):
    held = db.get(GameWrestlerDB, "a")
    asked.clear()
    found = lookups.by_ids(db, GameWrestlerDB, ["c", "a", "nobody", None, "a"])
    assert list(found) == ["a", "c"] and found["a"] is held
    assert len(asked) == 1
    asked.clear()
    assert list(lookups.by_ids(db, GameWrestlerDB, ["a", "c"])) == ["a", "c"]
    assert asked == []


def test_rows_gives_what_the_query_gives_with_or_without_held_rows(db):
    query = db.query(GameWrestlerDB).filter_by(world_id="w").order_by(GameWrestlerDB.name.desc())
    plain = [w.id for w in lookups.rows(query)]
    held = query.all()
    lookups.hold(db, "wrestlers", held)
    assert plain == ["c", "b", "a"]
    assert lookups.rows(query) == held
