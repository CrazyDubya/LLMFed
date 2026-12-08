"""Branches that replay their seed, branches that take a new one, and replaying from day one."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import llm_policy, rng
from game_service.replay_service import differing_tables, replay_from_day_one, world_fingerprint
from game_service.snapshot_service import create_snapshot, restore_snapshot
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models import ids
from models.game_models import Base, GameFederationDB, PlayerDB, WorldDB


@pytest.fixture
def db(monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def ten_days_in(db):
    """A seeded world run ten days, checkpointed, then run ten more."""
    world = create_world(db, "Original", world_config={"seed": 77})
    WorldTicker(db, world.id).tick(10)
    snapshot = create_snapshot(db, world.id)["data"]
    WorldTicker(db, world.id).tick(10)
    return world.id, snapshot


def test_a_replay_branch_plays_out_the_same(db, ten_days_in):
    original, snapshot = ten_days_in
    result = restore_snapshot(db, snapshot)
    assert (result["seed_mode"], result["seed"]) == ("replay", 77)
    WorldTicker(db, result["world_id"]).tick(10)
    assert differing_tables(world_fingerprint(db, original), world_fingerprint(db, result["world_id"])) == []


def test_branch_ids_move_into_the_branch_namespace(db, ten_days_in):
    original, snapshot = ten_days_in
    branch = restore_snapshot(db, snapshot)["world_id"]
    before = {f.name: f.id for f in db.query(GameFederationDB).filter_by(world_id=original)}
    after = {f.name: f.id for f in db.query(GameFederationDB).filter_by(world_id=branch)}
    assert before.keys() == after.keys()
    for name, old in before.items():
        new = after[name]
        assert new != old
        assert new == ids.rebase(old, branch)
        assert ids.stable_key(new) == ids.stable_key(old)  # Same weekly show day


def test_an_alternate_branch_goes_differently(db, ten_days_in):
    original, snapshot = ten_days_in
    result = restore_snapshot(db, snapshot, seed_mode="alternate", seed=5)
    assert (result["seed_mode"], result["seed"]) == ("alternate", 5)
    assert rng.world_seed(db.get(WorldDB, result["world_id"])) == 5
    WorldTicker(db, result["world_id"]).tick(10)
    assert "matches" in differing_tables(
        world_fingerprint(db, original), world_fingerprint(db, result["world_id"]),
    )


def test_an_alternate_branch_without_a_seed_gets_a_new_one(db, ten_days_in):
    _, snapshot = ten_days_in
    result = restore_snapshot(db, snapshot, seed_mode="alternate")
    assert isinstance(result["seed"], int) and result["seed"] != 77


def test_seed_choice_is_checked(db, ten_days_in):
    _, snapshot = ten_days_in
    with pytest.raises(ValueError, match="seed_mode"):
        restore_snapshot(db, snapshot, seed_mode="sideways")
    with pytest.raises(ValueError, match="alternate"):
        restore_snapshot(db, snapshot, seed=3)


def test_restoring_in_place_replays_the_same_days(db):
    world = create_world(db, "Undo", world_config={"seed": 31})
    WorldTicker(db, world.id).tick(5)
    snapshot = create_snapshot(db, world.id)["data"]
    WorldTicker(db, world.id).tick(7)
    first = world_fingerprint(db, world.id)
    restore_snapshot(db, snapshot, target_world_id=world.id, create_new_world=False)
    db.expire_all()
    WorldTicker(db, world.id).tick(7)
    assert differing_tables(first, world_fingerprint(db, world.id)) == []


def test_replay_from_day_one_matches(db, ten_days_in):
    original, _ = ten_days_in
    result = replay_from_day_one(db, original)
    assert result["days"] == 20
    assert result["compared"] and result["matches"], result["differences"]
    assert result["notes"] == []
    replay = db.get(WorldDB, result["replay_world_id"])
    assert replay.is_active is False  # The scheduler leaves it alone
    assert replay.current_tick == 20


def test_replay_from_day_one_names_what_it_cant_replay(db):
    world = create_world(db, "Played", world_config={"seed": 8})
    llm_policy.set_settings(world, {"mode": "full"})
    db.add(PlayerDB(user_id="someone", world_id=world.id, player_type="promoter"))
    db.commit()
    result = replay_from_day_one(db, world.id, days=0)
    assert result["compared"] and result["matches"]
    assert len(result["notes"]) == 2


def test_replay_needs_a_seed_and_the_same_length_to_compare(db):
    world = create_world(db, "Old")
    world.world_config = {}
    db.commit()
    with pytest.raises(ValueError, match="before worlds had seeds"):
        replay_from_day_one(db, world.id)
    world.world_config = {"seed": 4}
    WorldTicker(db, world.id).tick(2)
    db.commit()
    result = replay_from_day_one(db, world.id, days=1)
    assert not result["compared"] and not result["matches"]
