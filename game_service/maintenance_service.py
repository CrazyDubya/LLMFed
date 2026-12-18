"""
Maintenance Service — data lifecycle management for long-running simulations.

Provides:
- Narrative log archival (move old logs to an archive table or prune)
- Engine request cleanup (purge old processed requests)
- Bounded sliding-window metrics aggregation
- Database statistics and health checks
- Tag match result backfill (credit both winning partners)
"""

import logging
from datetime import datetime
from typing import Dict, Any, Optional

from sqlalchemy import func, select, delete, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from core_engine import match_rules
from models.db_models import NarrativeLogDB, EngineRequestDB

logger = logging.getLogger(__name__)

# Default retention: keep the last N entries in each table
DEFAULT_NARRATIVE_RETENTION = 10_000
DEFAULT_ENGINE_REQUEST_RETENTION = 5_000


async def archive_narrative_logs(
    db: AsyncSession,
    retention_count: int = DEFAULT_NARRATIVE_RETENTION,
) -> int:
    """Delete the oldest narrative logs beyond the retention window.

    Returns the number of rows deleted.
    """
    total = await db.scalar(select(func.count(NarrativeLogDB.id))) or 0
    if total <= retention_count:
        return 0

    to_delete = total - retention_count
    # Find the cutoff ID
    cutoff_row = (
        (await db.execute(select(NarrativeLogDB.id).order_by(NarrativeLogDB.id.asc()).offset(to_delete - 1).limit(1))).first()
    )
    if cutoff_row is None:
        return 0

    deleted = (
        (await db.execute(delete(NarrativeLogDB).where(NarrativeLogDB.id <= cutoff_row[0]).execution_options(synchronize_session=False))).rowcount
    )
    await db.commit()
    logger.info("Archived %d narrative logs (kept %d)", deleted, retention_count)
    return deleted


async def archive_engine_requests(
    db: AsyncSession,
    retention_count: int = DEFAULT_ENGINE_REQUEST_RETENTION,
) -> int:
    """Delete the oldest processed engine requests beyond the retention window.

    Returns the number of rows deleted.
    """
    total = (
        await db.scalar(select(func.count(EngineRequestDB.id)).where(EngineRequestDB.status == "processed"))
        or 0
    )
    if total <= retention_count:
        return 0

    to_delete = total - retention_count
    cutoff_row = (
        (await db.execute(select(EngineRequestDB.id).where(EngineRequestDB.status == "processed").order_by(EngineRequestDB.id.asc()).offset(to_delete - 1).limit(1))).first()
    )
    if cutoff_row is None:
        return 0

    deleted = (
        (await db.execute(delete(EngineRequestDB).where(EngineRequestDB.id <= cutoff_row[0], EngineRequestDB.status == "processed").execution_options(synchronize_session=False))).rowcount
    )
    await db.commit()
    logger.info("Archived %d engine requests (kept %d)", deleted, retention_count)
    return deleted


async def archive_game_narrative_logs(
    db: AsyncSession,
    world_id: str,
    retention_days: int = 90,
    current_game_date: Optional[str] = None,
) -> int:
    """Delete game narrative logs older than *retention_days* game-days.

    Requires the current game date (YYYY-MM-DD string) to compute the cutoff.
    Returns the number of rows deleted.
    """
    from models.show_models import GameNarrativeLogDB

    if current_game_date is None:
        from models.game_models import WorldDB

        world = await db.get(WorldDB, world_id)
        if world is None:
            return 0
        current_game_date = getattr(world, "current_game_date", None)
        if current_game_date is None:
            return 0

    # Parse and compute cutoff
    try:
        from datetime import timedelta

        current_dt = datetime.strptime(current_game_date, "%Y-%m-%d")
        cutoff_dt = current_dt - timedelta(days=retention_days)
        cutoff_date = cutoff_dt.strftime("%Y-%m-%d")
    except ValueError:
        logger.warning("Invalid game date format: %s", current_game_date)
        return 0

    deleted = (
        (await db.execute(delete(GameNarrativeLogDB).where(GameNarrativeLogDB.world_id == world_id, GameNarrativeLogDB.game_date < cutoff_date).execution_options(synchronize_session=False))).rowcount
    )
    await db.commit()
    if deleted:
        logger.info(
            "Archived %d game narrative logs for world %s (before %s)",
            deleted,
            world_id,
            cutoff_date,
        )
    return deleted


async def credit_tag_team_partners(db: AsyncSession) -> int:
    """Mark the pinner's partner as a winner in completed tag matches.

    Tag matches used to credit only the wrestler who scored the fall, so their
    partner's record showed a loss. Idempotent; returns the rows corrected.
    """
    from models.show_models import MatchDB, MatchParticipantDB

    winner = aliased(MatchParticipantDB)
    winning_team = (
        select(winner.team)
        .join(MatchDB, MatchDB.id == winner.match_id)
        .where(
            winner.match_id == MatchParticipantDB.match_id,
            winner.wrestler_id == MatchDB.winner_id,
            winner.role == "competitor",
            MatchDB.match_type.in_(match_rules.SIDE_MATCHES),
            MatchDB.is_completed,
        )
        .scalar_subquery()
    )
    updated = (
        (await db.execute(update(MatchParticipantDB).where(MatchParticipantDB.role == "competitor", MatchParticipantDB.is_winner.isnot(True), MatchParticipantDB.team == winning_team).values({MatchParticipantDB.is_winner: True}).execution_options(synchronize_session=False))).rowcount
    )
    await db.commit()
    if updated:
        logger.info("Credited %d tag team partners with their match wins", updated)
    return updated


async def run_full_maintenance(
    db: AsyncSession,
    narrative_retention: int = DEFAULT_NARRATIVE_RETENTION,
    engine_request_retention: int = DEFAULT_ENGINE_REQUEST_RETENTION,
) -> Dict[str, int]:
    """Run all maintenance tasks and return a summary of actions taken."""
    results = {}
    try:
        results["narrative_logs_deleted"] = await archive_narrative_logs(
            db, narrative_retention
        )
    except Exception as e:
        logger.error("Narrative log archival failed: %s", e)
        await db.rollback()
        results["narrative_logs_deleted"] = -1

    try:
        results["engine_requests_deleted"] = await archive_engine_requests(
            db, engine_request_retention
        )
    except Exception as e:
        logger.error("Engine request archival failed: %s", e)
        await db.rollback()
        results["engine_requests_deleted"] = -1

    try:
        results["tag_partner_wins_credited"] = await credit_tag_team_partners(db)
    except Exception as e:
        logger.error("Tag partner win backfill failed: %s", e)
        await db.rollback()
        results["tag_partner_wins_credited"] = -1

    return results


async def get_table_stats(db: AsyncSession) -> Dict[str, Any]:
    """Return row counts for key tables (useful for monitoring)."""
    stats = {}
    for model, name in [
        (NarrativeLogDB, "narrative_logs"),
        (EngineRequestDB, "engine_requests"),
    ]:
        try:
            stats[name] = await db.scalar(select(func.count(model.id))) or 0
        except Exception:
            stats[name] = -1

    # Game tables (may not exist if game service not used)
    try:
        from models.show_models import GameNarrativeLogDB

        stats["game_narrative_logs"] = (
            await db.scalar(select(func.count(GameNarrativeLogDB.id))) or 0
        )
    except Exception:
        stats["game_narrative_logs"] = -1

    try:
        from models.show_models import ShowDB

        stats["shows"] = await db.scalar(select(func.count(ShowDB.id))) or 0
    except Exception:
        stats["shows"] = -1

    try:
        from models.show_models import MatchDB

        stats["matches"] = await db.scalar(select(func.count(MatchDB.id))) or 0
    except Exception:
        stats["matches"] = -1

    return stats
