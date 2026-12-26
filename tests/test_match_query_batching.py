"""Query-count regression tests for batched match simulation and aftermath SQL."""

from contextlib import contextmanager
import random

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from core_engine.match_aftermath import (
    HEAT_STORYLINE_LINK,
    process_match_aftermath,
)
from core_engine.match_db_integration import simulate_match_from_db
from game_service.world_service import create_world
from models.game_models import (
    Base,
    GameWrestlerDB,
    MatchDB,
    MatchEventDB,
    MatchParticipantDB,
    StorylineDB,
    StorylineParticipantDB,
    WrestlerRelationshipDB,
)


@pytest.fixture
def db_env():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield engine, session
    finally:
        session.close()
        engine.dispose()


@contextmanager
def capture_sql(engine):
    statements = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.strip())

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)


def _count_matching(statements, predicate):
    return sum(1 for sql in statements if predicate(sql.upper()))


def test_singles_match_bulk_inserts_match_events_in_order(db_env):
    engine, db = db_env
    world = create_world(db, "BatchSingles", world_config={"seed": 42})
    wrestlers = (
        db.query(GameWrestlerDB)
        .filter(GameWrestlerDB.world_id == world.id)
        .order_by(GameWrestlerDB.id)
        .limit(2)
        .all()
    )
    assert len(wrestlers) == 2

    # Seed an existing relationship with >= 3 matches so chemistry bonus path runs
    w1, w2 = sorted([wrestlers[0].id, wrestlers[1].id])
    db.add(WrestlerRelationshipDB(
        world_id=world.id,
        wrestler1_id=w1,
        wrestler2_id=w2,
        matches_together=5,
        total_rating=20.0,
        chemistry_score=4.0,
        rivalry_heat=15,
        trust_level=70,
    ))

    match = MatchDB(
        world_id=world.id,
        match_type="singles",
    )
    db.add(match)
    db.flush()
    for w in wrestlers:
        db.add(MatchParticipantDB(
            match_id=match.id,
            wrestler_id=w.id,
            role="competitor",
        ))
    db.commit()

    random.seed(42)
    with capture_sql(engine) as statements:
        result = simulate_match_from_db(db, match, game_date="2026-01-10")
        db.flush()

    assert len(result.spots) > 0

    insert_match_events = _count_matching(
        statements,
        lambda s: s.startswith("INSERT INTO MATCH_EVENTS"),
    )
    select_wrestler_stats = _count_matching(
        statements,
        lambda s: s.startswith("SELECT") and "FROM WRESTLER_STATS" in s,
    )
    select_relationships = _count_matching(
        statements,
        lambda s: s.startswith("SELECT") and "FROM WRESTLER_RELATIONSHIPS" in s,
    )

    assert insert_match_events <= 1
    assert select_wrestler_stats <= 1
    assert select_relationships <= 1

    persisted = (
        db.query(MatchEventDB)
        .filter(MatchEventDB.match_id == match.id)
        .order_by(MatchEventDB.tick, MatchEventDB.id)
        .all()
    )
    assert len(persisted) == len(result.spots)

    # Verify exact (tick, id) order and explicit default columns match result.spots
    ids = [ev.id for ev in persisted]
    assert ids == sorted(ids)
    for ev, spot in zip(persisted, result.spots):
        assert ev.tick == spot.tick
        assert ev.acting_wrestler_id == spot.attacker_id
        assert ev.target_wrestler_id == spot.defender_id
        assert ev.event_type == spot.move_type
        assert ev.description == spot.description
        assert ev.crowd_reaction == spot.crowd_reaction
        assert ev.heat_change == spot.heat_change
        assert ev.momentum_change == 0
        assert ev.damage == spot.damage


def test_battle_royal_aftermath_batches_queries_and_storyline_heat(db_env):
    engine, db = db_env
    world = create_world(db, "BatchBattleRoyal", world_config={"seed": 42})
    wrestlers = (
        db.query(GameWrestlerDB)
        .filter(GameWrestlerDB.world_id == world.id)
        .order_by(GameWrestlerDB.id)
        .limit(8)
        .all()
    )
    assert len(wrestlers) == 8

    # Normalize all participants to the same alignment so only the seeded
    # active storyline feud adds rivalry heat.
    for w in wrestlers:
        w.alignment = "face"

    linked_w1, linked_w2 = sorted([wrestlers[1].id, wrestlers[4].id])
    feud = StorylineDB(
        world_id=world.id,
        name="Battle Royal Grudge",
        status="active",
        heat=60,
    )
    db.add(feud)
    db.flush()
    for wid in (linked_w1, linked_w2):
        db.add(StorylineParticipantDB(
            storyline_id=feud.id,
            wrestler_id=wid,
        ))

    match = MatchDB(
        world_id=world.id,
        match_type="battle_royal",
        stipulation="No DQ",
        is_title_match=False,
    )
    db.add(match)
    db.flush()
    for w in wrestlers:
        db.add(MatchParticipantDB(
            match_id=match.id,
            wrestler_id=w.id,
            role="competitor",
        ))
    db.commit()

    random.seed(42)
    with capture_sql(engine) as statements:
        result = simulate_match_from_db(db, match, game_date="2026-01-10")
        process_match_aftermath(db, match, "2026-01-10")

    assert len(result.spots) > 0

    insert_match_events = _count_matching(
        statements,
        lambda s: s.startswith("INSERT INTO MATCH_EVENTS"),
    )
    select_wrestler_stats = _count_matching(
        statements,
        lambda s: s.startswith("SELECT") and "FROM WRESTLER_STATS" in s,
    )
    select_relationships = _count_matching(
        statements,
        lambda s: s.startswith("SELECT") and "FROM WRESTLER_RELATIONSHIPS" in s,
    )
    select_storylines = _count_matching(
        statements,
        lambda s: s.startswith("SELECT") and "FROM STORYLINES" in s,
    )
    select_narrative_logs = _count_matching(
        statements,
        lambda s: s.startswith("SELECT") and "FROM GAME_NARRATIVE_LOGS" in s,
    )

    assert insert_match_events <= 1
    assert select_wrestler_stats <= 2
    assert select_relationships <= 2
    assert select_storylines <= 1
    assert select_narrative_logs == 0

    # Verify all 28 pairs were recorded and only the linked pair got HEAT_STORYLINE_LINK
    rels = (
        db.query(WrestlerRelationshipDB)
        .filter(WrestlerRelationshipDB.world_id == world.id)
        .all()
    )
    assert len(rels) == 28

    for rel in rels:
        pair = (rel.wrestler1_id, rel.wrestler2_id)
        if pair == (linked_w1, linked_w2):
            assert rel.rivalry_heat == HEAT_STORYLINE_LINK
        else:
            assert rel.rivalry_heat == 0
