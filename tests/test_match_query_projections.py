"""Regression tests for MatchDB JSON deferral, column projections, and _big_moments SQL limit."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from agent_service.database import get_db_sync
from api_gateway.routes.booking_routes import router as booking_router
from api_gateway.security import TokenData, get_current_user
from game_service import analytics_service, season_service, show_service, timeline_service
from models.game_models import (
    Base,
    GameFederationDB,
    GameNarrativeLogDB,
    GameWrestlerDB,
    MatchDB,
    MatchParticipantDB,
    ShowDB,
    ShowSegmentDB,
    WorldDB,
    WorldSpectatorDB,
)
from models.game_schemas import ShowSegmentResponse


@pytest.fixture
def db_and_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        yield session, engine, Session
    finally:
        session.close()
        engine.dispose()


def _seed_completed_worlds(db):
    sim_log = [
        {"tick": i, "action": "suplex", "highlight_tier": 2 if i == 0 else 1}
        for i in range(5)
    ]
    commentary = {
        "lines": [
            {"spot_index": 0, "speaker": "play_by_play", "line": "What a suplex!"},
        ],
    }

    worlds = []
    shows = []
    matches = []
    wrestlers_by_world = []

    for w_idx, world_name in enumerate(("World A", "World B")):
        world = WorldDB(name=world_name, current_game_date="2026-12-01")
        db.add(world)
        db.flush()

        fed = GameFederationDB(world_id=world.id, name="Test Fed")
        db.add(fed)
        db.flush()

        w1 = GameWrestlerDB(world_id=world.id, name="Ace", popularity=80, age=24, is_active=True)
        w2 = GameWrestlerDB(world_id=world.id, name="Blaze", popularity=75, age=27, is_active=True)
        db.add_all([w1, w2])
        db.flush()

        show = ShowDB(
            world_id=world.id,
            federation_id=fed.id,
            name="Friday Night",
            game_date="2026-06-15",
            attendance=4000,
            capacity=5000,
            is_completed=True,
        )
        db.add(show)
        db.flush()

        winner = w1 if w_idx == 0 else w2
        match = MatchDB(
            world_id=world.id,
            match_type="singles",
            winner_id=winner.id,
            finish_type="pinfall",
            finish_description="Clean pinfall",
            match_rating=4.5,
            crowd_heat=88,
            duration_minutes=15,
            is_completed=True,
            simulation_log=sim_log,
            commentary=commentary,
        )
        db.add(match)
        db.flush()

        db.add_all([
            MatchParticipantDB(
                match_id=match.id, wrestler_id=w1.id, is_winner=(winner.id == w1.id), role="competitor"
            ),
            MatchParticipantDB(
                match_id=match.id, wrestler_id=w2.id, is_winner=(winner.id == w2.id), role="competitor"
            ),
            ShowSegmentDB(
                show_id=show.id, position=1, segment_type="match", match_id=match.id, is_completed=True
            ),
        ])
        db.flush()

        worlds.append(world)
        shows.append(show)
        matches.append(match)
        wrestlers_by_world.append((w1, w2))

    db.commit()
    return {
        "world_a": worlds[0].id,
        "world_b": worlds[1].id,
        "show_a": shows[0].id,
        "match_a": matches[0].id,
        "wrestler_a1": wrestlers_by_world[0][0].id,
        "sim_log": sim_log,
        "commentary": commentary,
    }


def _collect_sql(engine, fn):
    statements = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)
    return result, statements


def _assert_no_match_blob_selects(statements, label):
    bad = [
        stmt for stmt in statements
        if "SELECT" in stmt.upper()
        and ("matches.simulation_log" in stmt or "matches.commentary" in stmt)
    ]
    assert not bad, f"{label} selected MatchDB JSON blob columns: {bad}"


def test_read_paths_never_select_match_json_blobs(db_and_engine):
    db, engine, Session = db_and_engine
    seeded = _seed_completed_worlds(db)

    # 1. show_service.get_show_card (+ ShowSegmentResponse serialization)
    def run_show_card():
        s = Session()
        try:
            segs = show_service.get_show_card(s, seeded["show_a"])
            serialized = [ShowSegmentResponse.model_validate(seg) for seg in segs]
            return serialized
        finally:
            s.close()

    serialized_segs, stmts = _collect_sql(engine, run_show_card)
    _assert_no_match_blob_selects(stmts, "show_service.get_show_card")
    assert len(serialized_segs) == 1
    assert len(serialized_segs[0].participants) == 2

    # 2. timeline_service.compare_worlds
    def run_compare():
        s = Session()
        try:
            return timeline_service.compare_worlds(s, seeded["world_a"], seeded["world_b"])
        finally:
            s.close()

    comparison, stmts = _collect_sql(engine, run_compare)
    _assert_no_match_blob_selects(stmts, "timeline_service.compare_worlds")
    assert comparison["first_divergence"] == {
        "date": "2026-06-15",
        "show": "Friday Night",
        "kind": "winner",
        "a": "Ace beat Blaze",
        "b": "Blaze beat Ace",
    }

    # 3. season_service._match_rows and season_service.nominate
    def run_season():
        s = Session()
        try:
            rows = season_service._match_rows(s, seeded["world_a"], "2026-01-01", "2026-12-31")
            world = s.get(WorldDB, seeded["world_a"])
            awards = season_service.nominate(s, world, "2026-12-01")
            return rows, awards
        finally:
            s.close()

    (match_rows, awards), stmts = _collect_sql(engine, run_season)
    _assert_no_match_blob_selects(stmts, "season_service._match_rows / nominate")
    assert len(match_rows) == 1
    assert any(a.category == "match" and a.nominees for a in awards)

    # 4. analytics_service.wrestler_performance
    def run_analytics():
        s = Session()
        try:
            return analytics_service.wrestler_performance(s, seeded["world_a"], seeded["wrestler_a1"])
        finally:
            s.close()

    perf, stmts = _collect_sql(engine, run_analytics)
    _assert_no_match_blob_selects(stmts, "analytics_service.wrestler_performance")
    assert perf["total_matches"] == 1
    assert perf["wins"] == 1
    assert perf["avg_match_rating"] == 4.5
    assert perf["recent_matches"][0]["match_id"] == seeded["match_a"]


def test_big_moments_uses_sql_anti_join_and_limit(db_and_engine):
    db, engine, Session = db_and_engine
    wa = WorldDB(name="Alpha", current_game_date="2026-12-01")
    wb = WorldDB(name="Beta", current_game_date="2026-12-01")
    db.add_all([wa, wb])
    db.flush()

    # Seed 15 shared big moments (more than MAX_MOMENTS=10) before unique moments in each world.
    for i in range(15):
        day = f"2026-01-{1 + i:02d}"
        db.add(GameNarrativeLogDB(
            world_id=wa.id, game_date=day, tick=i, event_type="milestone",
            description=f"Shared big moment {i}", importance=9,
        ))
        db.add(GameNarrativeLogDB(
            world_id=wb.id, game_date=day, tick=i, event_type="milestone",
            description=f"Shared big moment {i}", importance=9,
        ))

    # Seed 12 unique moments in each world after the shared ones.
    for i in range(12):
        day = f"2026-02-{1 + i:02d}"
        db.add(GameNarrativeLogDB(
            world_id=wa.id, game_date=day, tick=100 + i, event_type="milestone",
            description=f"Alpha unique {i}", importance=8,
        ))
        db.add(GameNarrativeLogDB(
            world_id=wb.id, game_date=day, tick=100 + i, event_type="milestone",
            description=f"Beta unique {i}", importance=8,
        ))
    db.commit()

    s = Session()
    try:
        side_a = timeline_service._load_side(s, s.get(WorldDB, wa.id), timeline_service.MATCHED_BY_NAME, None)
        side_b = timeline_service._load_side(s, s.get(WorldDB, wb.id), timeline_service.MATCHED_BY_NAME, None)
        result, stmts = _collect_sql(
            engine,
            lambda: timeline_service._big_moments(s, side_a, side_b, None),
        )
    finally:
        s.close()

    # Both worlds should receive the exact first 10 unique moments (not truncated by shared ones).
    assert [m["description"] for m in result["only_in_a"]] == [f"Alpha unique {i}" for i in range(10)]
    assert [m["description"] for m in result["only_in_b"]] == [f"Beta unique {i}" for i in range(10)]

    # Verify both SQL queries used a SQL LIMIT clause and anti-join subquery.
    moment_selects = [stmt for stmt in stmts if "game_narrative_logs" in stmt]
    assert len(moment_selects) == 2
    for stmt in moment_selects:
        upper = stmt.upper()
        assert "LIMIT" in upper, f"Expected SQL LIMIT in _big_moments query: {stmt}"
        assert "NOT IN" in upper, f"Expected SQL NOT IN anti-join in _big_moments query: {stmt}"


def test_play_by_play_still_returns_full_spots_and_commentary(db_and_engine):
    db, _engine, _Session = db_and_engine
    seeded = _seed_completed_worlds(db)

    db.add(WorldSpectatorDB(world_id=seeded["world_a"], user_id="test-user"))
    db.commit()
    app = FastAPI()
    app.include_router(booking_router)
    app.dependency_overrides[get_db_sync] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: TokenData(user_id="test-user")

    with TestClient(app, base_url="http://localhost") as client:
        resp = client.get(f"/game/matches/{seeded['match_a']}/play-by-play")

    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert len(payload["spots"]) == len(seeded["sim_log"])
    assert payload["spots"][0]["action"] == "suplex"
    assert payload["spots"][0]["index"] == 0
    assert payload["commentary"] == seeded["commentary"]
