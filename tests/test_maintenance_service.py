"""Tests for the maintenance service — data lifecycle management."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core_engine.match_aftermath import compute_win_loss
from models.db_models import Base, NarrativeLogDB, EngineRequestDB
from models.game_models import GameWrestlerDB, MatchDB, MatchParticipantDB, WorldDB
from game_service.maintenance_service import (
    archive_narrative_logs,
    archive_engine_requests,
    credit_tag_team_partners,
    run_full_maintenance,
    get_table_stats,
)


@pytest.fixture
def db_session():
    """Create an in-memory SQLite database for testing."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()


def _add_narrative_logs(db, count):
    for i in range(count):
        db.add(NarrativeLogDB(
            tick_id=f"tick_{i}",
            time_index=i,
            agent_id=f"agent_{i % 3}",
            role="participant",
            description=f"Event {i}",
        ))
    db.commit()


def _add_engine_requests(db, count, status="processed"):
    for i in range(count):
        db.add(EngineRequestDB(
            request_id=f"req_{i}_{status}",
            agent_id=f"agent_{i % 3}",
            due_tick=i,
            context_json="{}",
            status=status,
        ))
    db.commit()


class TestArchiveNarrativeLogs:
    def test_no_deletion_under_retention(self, db_session):
        _add_narrative_logs(db_session, 50)
        deleted = archive_narrative_logs(db_session, retention_count=100)
        assert deleted == 0
        assert db_session.query(NarrativeLogDB).count() == 50

    def test_deletes_oldest_beyond_retention(self, db_session):
        _add_narrative_logs(db_session, 100)
        deleted = archive_narrative_logs(db_session, retention_count=30)
        assert deleted == 70
        assert db_session.query(NarrativeLogDB).count() == 30

    def test_exact_retention_no_delete(self, db_session):
        _add_narrative_logs(db_session, 50)
        deleted = archive_narrative_logs(db_session, retention_count=50)
        assert deleted == 0


class TestArchiveEngineRequests:
    def test_no_deletion_under_retention(self, db_session):
        _add_engine_requests(db_session, 20)
        deleted = archive_engine_requests(db_session, retention_count=100)
        assert deleted == 0

    def test_deletes_oldest_beyond_retention(self, db_session):
        _add_engine_requests(db_session, 80)
        deleted = archive_engine_requests(db_session, retention_count=20)
        assert deleted == 60
        assert (
            db_session.query(EngineRequestDB)
            .filter(EngineRequestDB.status == "processed")
            .count()
            == 20
        )

    def test_only_deletes_processed(self, db_session):
        _add_engine_requests(db_session, 50, status="processed")
        _add_engine_requests(db_session, 10, status="pending")
        deleted = archive_engine_requests(db_session, retention_count=10)
        assert deleted == 40
        # Pending requests untouched
        assert (
            db_session.query(EngineRequestDB)
            .filter(EngineRequestDB.status == "pending")
            .count()
            == 10
        )


class TestRunFullMaintenance:
    def test_full_maintenance(self, db_session):
        _add_narrative_logs(db_session, 200)
        _add_engine_requests(db_session, 100)

        results = run_full_maintenance(
            db_session,
            narrative_retention=50,
            engine_request_retention=30,
        )
        assert results["narrative_logs_deleted"] == 150
        assert results["engine_requests_deleted"] == 70

    def test_full_maintenance_no_work(self, db_session):
        results = run_full_maintenance(db_session)
        assert results["narrative_logs_deleted"] == 0
        assert results["engine_requests_deleted"] == 0


def _add_match(db, world, match_type, teams, winner_index):
    wrestlers = [GameWrestlerDB(world_id=world.id, name=f"{match_type} {i}") for i in range(len(teams))]
    db.add_all(wrestlers)
    db.flush()
    winner_id = wrestlers[winner_index].id if winner_index is not None else None
    match = MatchDB(world_id=world.id, match_type=match_type, is_completed=True, winner_id=winner_id)
    db.add(match)
    db.flush()
    db.add_all(MatchParticipantDB(match_id=match.id, wrestler_id=w.id, team=team, is_winner=w.id == winner_id)
               for w, team in zip(wrestlers, teams))
    db.commit()
    return [w.id for w in wrestlers]


class TestCreditTagTeamPartners:
    def test_backfills_partner_wins_once(self, db_session):
        world = WorldDB(name="Backfill World")
        db_session.add(world)
        db_session.flush()
        tag = _add_match(db_session, world, "tag_team", [0, 0, 1, 1], winner_index=1)
        singles = _add_match(db_session, world, "singles", [None, None], winner_index=0)
        legacy = _add_match(db_session, world, "tag_team", [0, 1, 2, 3], winner_index=0)
        draw = _add_match(db_session, world, "tag_team", [0, 0, 1, 1], winner_index=None)

        assert credit_tag_team_partners(db_session) == 1
        assert credit_tag_team_partners(db_session) == 0

        records = {wid: compute_win_loss(db_session, wid) for wid in tag + singles + legacy + draw}
        win, loss, tied = ({"wins": 1, "losses": 0, "draws": 0}, {"wins": 0, "losses": 1, "draws": 0},
                           {"wins": 0, "losses": 0, "draws": 1})
        assert [records[wid] for wid in tag] == [win, win, loss, loss]
        assert [records[wid] for wid in singles] == [win, loss]
        assert [records[wid] for wid in legacy] == [win, loss, loss, loss]
        assert [records[wid] for wid in draw] == [tied] * 4

    def test_full_maintenance_reports_backfill(self, db_session):
        world = WorldDB(name="Backfill World")
        db_session.add(world)
        db_session.flush()
        _add_match(db_session, world, "tag_team", [0, 0, 1, 1], winner_index=0)
        assert run_full_maintenance(db_session)["tag_partner_wins_credited"] == 1


class TestTableStats:
    def test_returns_counts(self, db_session):
        _add_narrative_logs(db_session, 10)
        _add_engine_requests(db_session, 5)
        stats = get_table_stats(db_session)
        assert stats["narrative_logs"] == 10
        assert stats["engine_requests"] == 5
