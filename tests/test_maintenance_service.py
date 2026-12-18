"""Tests for the maintenance service — data lifecycle management."""

from sqlalchemy.ext.asyncio import create_async_engine
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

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
async def db_session():
    """Create an in-memory SQLite database for testing."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(bind=engine, expire_on_commit=False)
    session = Session()
    yield session
    await session.close()


async def _add_narrative_logs(db, count):
    for i in range(count):
        db.add(NarrativeLogDB(
            tick_id=f"tick_{i}",
            time_index=i,
            agent_id=f"agent_{i % 3}",
            role="participant",
            description=f"Event {i}",
        ))
    await db.commit()


async def _add_engine_requests(db, count, status="processed"):
    for i in range(count):
        db.add(EngineRequestDB(
            request_id=f"req_{i}_{status}",
            agent_id=f"agent_{i % 3}",
            due_tick=i,
            context_json="{}",
            status=status,
        ))
    await db.commit()


class TestArchiveNarrativeLogs:
    async def test_no_deletion_under_retention(self, db_session):
        await _add_narrative_logs(db_session, 50)
        deleted = await archive_narrative_logs(db_session, retention_count=100)
        assert deleted == 0
        assert (await db_session.scalar(select(func.count()).select_from(NarrativeLogDB)) or 0) == 50

    async def test_deletes_oldest_beyond_retention(self, db_session):
        await _add_narrative_logs(db_session, 100)
        deleted = await archive_narrative_logs(db_session, retention_count=30)
        assert deleted == 70
        assert (await db_session.scalar(select(func.count()).select_from(NarrativeLogDB)) or 0) == 30

    async def test_exact_retention_no_delete(self, db_session):
        await _add_narrative_logs(db_session, 50)
        deleted = await archive_narrative_logs(db_session, retention_count=50)
        assert deleted == 0


class TestArchiveEngineRequests:
    async def test_no_deletion_under_retention(self, db_session):
        await _add_engine_requests(db_session, 20)
        deleted = await archive_engine_requests(db_session, retention_count=100)
        assert deleted == 0

    async def test_deletes_oldest_beyond_retention(self, db_session):
        await _add_engine_requests(db_session, 80)
        deleted = await archive_engine_requests(db_session, retention_count=20)
        assert deleted == 60
        assert (
            (await db_session.scalar(select(func.count()).select_from(EngineRequestDB).where(EngineRequestDB.status == "processed")) or 0)
            == 20
        )

    async def test_only_deletes_processed(self, db_session):
        await _add_engine_requests(db_session, 50, status="processed")
        await _add_engine_requests(db_session, 10, status="pending")
        deleted = await archive_engine_requests(db_session, retention_count=10)
        assert deleted == 40
        # Pending requests untouched
        assert (
            (await db_session.scalar(select(func.count()).select_from(EngineRequestDB).where(EngineRequestDB.status == "pending")) or 0)
            == 10
        )


class TestRunFullMaintenance:
    async def test_full_maintenance(self, db_session):
        await _add_narrative_logs(db_session, 200)
        await _add_engine_requests(db_session, 100)

        results = await run_full_maintenance(
            db_session,
            narrative_retention=50,
            engine_request_retention=30,
        )
        assert results["narrative_logs_deleted"] == 150
        assert results["engine_requests_deleted"] == 70

    async def test_full_maintenance_no_work(self, db_session):
        results = await run_full_maintenance(db_session)
        assert results["narrative_logs_deleted"] == 0
        assert results["engine_requests_deleted"] == 0


async def _add_match(db, world, match_type, teams, winner_index):
    wrestlers = [GameWrestlerDB(world_id=world.id, name=f"{match_type} {i}") for i in range(len(teams))]
    db.add_all(wrestlers)
    await db.flush()
    winner_id = wrestlers[winner_index].id if winner_index is not None else None
    match = MatchDB(world_id=world.id, match_type=match_type, is_completed=True, winner_id=winner_id)
    db.add(match)
    await db.flush()
    db.add_all(MatchParticipantDB(match_id=match.id, wrestler_id=w.id, team=team, is_winner=w.id == winner_id)
               for w, team in zip(wrestlers, teams))
    await db.commit()
    return [w.id for w in wrestlers]


class TestCreditTagTeamPartners:
    async def test_backfills_partner_wins_once(self, db_session):
        world = WorldDB(name="Backfill World")
        db_session.add(world)
        await db_session.flush()
        tag = await _add_match(db_session, world, "tag_team", [0, 0, 1, 1], winner_index=1)
        singles = await _add_match(db_session, world, "singles", [None, None], winner_index=0)
        legacy = await _add_match(db_session, world, "tag_team", [0, 1, 2, 3], winner_index=0)
        draw = await _add_match(db_session, world, "tag_team", [0, 0, 1, 1], winner_index=None)

        assert await credit_tag_team_partners(db_session) == 1
        assert await credit_tag_team_partners(db_session) == 0

        records = {wid: await compute_win_loss(db_session, wid) for wid in tag + singles + legacy + draw}
        win, loss, tied = ({"wins": 1, "losses": 0, "draws": 0}, {"wins": 0, "losses": 1, "draws": 0},
                           {"wins": 0, "losses": 0, "draws": 1})
        assert [records[wid] for wid in tag] == [win, win, loss, loss]
        assert [records[wid] for wid in singles] == [win, loss]
        assert [records[wid] for wid in legacy] == [win, loss, loss, loss]
        assert [records[wid] for wid in draw] == [tied] * 4

    async def test_full_maintenance_reports_backfill(self, db_session):
        world = WorldDB(name="Backfill World")
        db_session.add(world)
        await db_session.flush()
        await _add_match(db_session, world, "tag_team", [0, 0, 1, 1], winner_index=0)
        assert (await run_full_maintenance(db_session))["tag_partner_wins_credited"] == 1


class TestTableStats:
    async def test_returns_counts(self, db_session):
        await _add_narrative_logs(db_session, 10)
        await _add_engine_requests(db_session, 5)
        stats = await get_table_stats(db_session)
        assert stats["narrative_logs"] == 10
        assert stats["engine_requests"] == 5
