"""Per-world seed (game_service.rng): the seed, not global random state, drives a world."""

import json
import random
import uuid
from unittest.mock import patch

import pytest
from sqlalchemy import DateTime, create_engine, select
from sqlalchemy.orm import sessionmaker

from game_service import rng
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import Base, GameWrestlerDB


def _session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine)()


def test_new_worlds_get_a_seed_and_keep_a_given_one():
    engine, db = _session()
    try:
        made = create_world(db, "Seedless")
        assert isinstance(made.world_config["seed"], int)
        given = create_world(db, "Seeded", world_config={"seed": "1234", "difficulty": "hard"})
        assert given.world_config == {"seed": 1234, "difficulty": "hard", "business_cycle": True}
        assert rng.world_seed(given) == 1234
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize("value,expected", [
    (7, 7), ("42", 42), (" -3 ", -3), (True, None), ("abc", None), (None, None), (1.5, None),
])
def test_normalize_seed(value, expected):
    assert rng.normalize_seed(value) == expected


def test_seeded_block_is_repeatable_and_restores_global_state():
    random.seed(1)
    expected_after = [random.random() for _ in range(3)]

    random.seed(1)
    with rng.seeded(99, "tick:1"):
        first = [random.random() for _ in range(3)]
    assert [random.random() for _ in range(3)] == expected_after

    random.seed(2)
    with rng.seeded(99, "tick:1"):
        assert [random.random() for _ in range(3)] == first
    with rng.seeded(99, "tick:2"):
        assert [random.random() for _ in range(3)] != first


def test_unseeded_block_is_a_no_op():
    random.seed(5)
    expected = random.random()
    random.seed(5)
    with rng.seeded(None, "tick:1"):
        assert random.random() == expected


def test_same_seed_gives_the_same_roster_whatever_the_global_state():
    rosters = []
    for noise in (1, 2):
        engine, db = _session()
        try:
            random.seed(noise)
            create_world(db, "Roster", world_config={"seed": 2026})
            rosters.append(sorted(
                (w.name, w.popularity, w.alignment) for w in db.query(GameWrestlerDB).all()
            ))
        finally:
            db.close()
            engine.dispose()
    assert rosters[0] == rosters[1]


def _fingerprint(seed, noise, days=7):
    """Create and tick a world with fixed ids and the given global noise."""
    ids = random.Random(99)
    with patch("uuid.uuid4", side_effect=lambda: uuid.UUID(int=ids.getrandbits(128), version=4)):
        engine, db = _session()
        try:
            random.seed(noise)
            world = create_world(db, "Replay", world_config={"seed": seed})
            random.seed(noise * 7)
            result = WorldTicker(db, world.id).tick(days)
            out = {"ticks": json.dumps(result, sort_keys=True, default=str)}
            for table in Base.metadata.sorted_tables:
                cols = [c for c in table.c if not isinstance(c.type, DateTime)]
                out[table.name] = sorted(
                    json.dumps(dict(row), sort_keys=True, default=str)
                    for row in db.execute(select(*cols)).mappings()
                )
            return out
        finally:
            db.close()
            engine.dispose()


def test_seed_alone_drives_a_week_of_ticks():
    first = _fingerprint(seed=5, noise=1)
    again = _fingerprint(seed=5, noise=2)
    other = _fingerprint(seed=6, noise=1)
    assert [k for k in first if first[k] != again[k]] == []
    assert first != other


def test_worlds_without_a_seed_tick_as_before():
    engine, db = _session()
    try:
        world = create_world(db, "Legacy")
        world.world_config = {}
        db.commit()
        random.seed(3)
        WorldTicker(db, world.id).tick(1)
        after_legacy = random.random()
        random.seed(3)
        world.world_config = {"seed": 1}
        db.commit()
        WorldTicker(db, world.id).tick(1)
        # A seeded day leaves the global stream where it found it; an unseeded
        # day consumes it, exactly as before this change.
        assert random.random() == random.Random(3).random()
        assert after_legacy != random.Random(3).random()
    finally:
        db.close()
        engine.dispose()
