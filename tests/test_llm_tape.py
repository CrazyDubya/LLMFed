"""The LLM tape: replay branches with AI storytelling on (game_service.llm_tape)."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import llm_policy, llm_tape
from game_service.replay_service import differing_tables, world_fingerprint
from game_service.snapshot_service import restore_snapshot, save_snapshot
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from models.game_models import Base, WorldDB
from models.tape_models import LLMTapeDB


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def _world(db, seed=77, budget=None):
    world = create_world(db, "Taped", world_config={"seed": seed})
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": budget})
    db.commit()
    return world


def _checkpoint_then_play(db, world, days=6):
    """Play a few days, checkpoint, play ``days`` more. Returns the checkpoint's data."""
    WorldTicker(db, world.id).tick(2)
    snap = save_snapshot(db, world.id, name="Before")
    WorldTicker(db, world.id).tick(days)
    return snap.data


def _make_fresh_replies_differ(fake_llm):
    """From here on, a fresh call gets text the original never saw."""
    fake_llm.queue(*[f"A reply nobody heard before, number {n}." for n in range(500)])


def test_a_replay_branch_reads_the_tape_and_calls_nothing(db, fake_llm):
    world = _world(db)
    data = _checkpoint_then_play(db, world)
    assert fake_llm.calls, "a full-mode week should call the LLM"
    _make_fresh_replies_differ(fake_llm)
    before = len(fake_llm.calls)

    branch = restore_snapshot(db, data)["world_id"]
    spent = llm_policy.usage_report(db, db.get(WorldDB, branch))["today"]
    WorldTicker(db, branch).tick(6)

    assert len(fake_llm.calls) == before
    assert differing_tables(world_fingerprint(db, world.id), world_fingerprint(db, branch)) == []
    assert llm_policy.usage_report(db, db.get(WorldDB, branch))["today"] == spent  # Replayed replies are free


def test_a_branch_of_a_branch_reads_its_grandparent(db, fake_llm):
    world = _world(db)
    data = _checkpoint_then_play(db, world, days=8)
    middle = restore_snapshot(db, data)["world_id"]
    WorldTicker(db, middle).tick(2)
    middle_snap = save_snapshot(db, middle, name="Middle")
    _make_fresh_replies_differ(fake_llm)
    before = len(fake_llm.calls)

    grandchild = restore_snapshot(db, middle_snap.data)["world_id"]
    WorldTicker(db, grandchild).tick(6)  # Days the middle branch never played

    assert len(fake_llm.calls) == before
    assert differing_tables(world_fingerprint(db, world.id), world_fingerprint(db, grandchild)) == []


def test_an_alternate_seed_calls_fresh(db, fake_llm):
    world = _world(db)
    data = _checkpoint_then_play(db, world)
    before = len(fake_llm.calls)
    branch = restore_snapshot(db, data, seed_mode="alternate", seed=5)["world_id"]
    WorldTicker(db, branch).tick(6)
    assert len(fake_llm.calls) > before


def test_rewinding_in_place_replays_the_same_replies(db, fake_llm):
    world = _world(db)
    data = _checkpoint_then_play(db, world)
    first = world_fingerprint(db, world.id)
    _make_fresh_replies_differ(fake_llm)
    before = len(fake_llm.calls)

    restore_snapshot(db, data, target_world_id=world.id, create_new_world=False)
    db.expire_all()
    WorldTicker(db, world.id).tick(6)

    assert len(fake_llm.calls) == before
    assert differing_tables(first, world_fingerprint(db, world.id)) == []


def test_budget_refusals_replay_too(db, fake_llm):
    fake_llm.cost_per_call = 0.01
    world = _world(db, budget=0.03)
    data = _checkpoint_then_play(db, world)
    refused = db.query(LLMTapeDB).filter(LLMTapeDB.world_id == world.id, LLMTapeDB.content == "no").count()
    assert refused, "a $0.03 day should run out of budget"
    before = len(fake_llm.calls)

    branch = restore_snapshot(db, data)["world_id"]
    WorldTicker(db, branch).tick(6)

    assert len(fake_llm.calls) == before
    assert differing_tables(world_fingerprint(db, world.id), world_fingerprint(db, branch)) == []


def test_a_failed_call_replays_as_the_template(db, fake_llm):
    world = _world(db)
    fake_llm.fail_with = RuntimeError("provider down")
    data = _checkpoint_then_play(db, world, days=3)
    assert db.query(LLMTapeDB).filter(
        LLMTapeDB.world_id == world.id, LLMTapeDB.content.is_(None),
    ).count()
    fake_llm.fail_with = None
    before = len(fake_llm.calls)

    branch = restore_snapshot(db, data)["world_id"]
    WorldTicker(db, branch).tick(3)

    assert len(fake_llm.calls) == before
    assert differing_tables(world_fingerprint(db, world.id), world_fingerprint(db, branch)) == []


def test_without_a_checkpoint_nothing_is_kept(db, fake_llm):
    world = _world(db)
    WorldTicker(db, world.id).tick(3)
    assert fake_llm.calls
    assert db.query(LLMTapeDB).count() == 0


def test_days_before_the_oldest_checkpoint_are_dropped(db, fake_llm):
    world = _world(db)
    WorldTicker(db, world.id).tick(3)
    save_snapshot(db, world.id, name="Day 3")
    WorldTicker(db, world.id).tick(4)
    ticks = {t for (t,) in db.query(LLMTapeDB.tick).filter(LLMTapeDB.world_id == world.id)}
    assert ticks and min(ticks) > 3
    assert llm_tape.size(db, world.id)["days"] == len(ticks)


def test_an_unseeded_world_keeps_no_tape(db, fake_llm):
    world = _world(db)
    world.world_config = {k: v for k, v in world.world_config.items() if k != "seed"}
    db.commit()
    WorldTicker(db, world.id).tick(2)
    save_snapshot(db, world.id, name="Unseeded")
    WorldTicker(db, world.id).tick(2)
    assert db.query(LLMTapeDB).count() == 0


def test_calls_outside_a_game_day_are_not_taped(db, fake_llm):
    from game_service.character_agent import _llm_call

    world = _world(db)
    with llm_policy.world_scope(db, world):
        text = _llm_call("system", "Say something to the locker room.", "fallback", feature="promo")
    assert text.startswith("Fake reply")
    assert db.query(LLMTapeDB).count() == 0


def test_prompts_match_across_branches():
    world_a = "11111111-1111-4111-8111-111111111111"
    world_b = "22222222-2222-4222-8222-222222222222"
    wrestler_a = "abcdef01-2345-8678-9abc-def012345678"
    wrestler_b = "12345678-2345-8678-9abc-def012345678"  # Same id, another world's namespace
    key_a = llm_tape.prompt_key("promo", f"World {world_a}", f"Call out {wrestler_a}", world_a)
    key_b = llm_tape.prompt_key("promo", f"World {world_b}", f"Call out {wrestler_b}", world_b)
    assert key_a == key_b
    assert key_a != llm_tape.prompt_key("social", f"World {world_a}", f"Call out {wrestler_a}", world_a)
