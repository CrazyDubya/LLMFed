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
from typing import Dict, Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from core_engine import match_rules
from models.db_models import NarrativeLogDB, EngineRequestDB

logger = logging.getLogger(__name__)

# Default retention: keep the last N entries in each table
DEFAULT_NARRATIVE_RETENTION = 10_000
DEFAULT_ENGINE_REQUEST_RETENTION = 5_000


def archive_narrative_logs(
    db: Session,
    retention_count: int = DEFAULT_NARRATIVE_RETENTION,
) -> int:
    """Delete the oldest narrative logs beyond the retention window.

    Returns the number of rows deleted.
    """
    total = db.query(func.count(NarrativeLogDB.id)).scalar() or 0
    if total <= retention_count:
        return 0

    to_delete = total - retention_count
    # Find the cutoff ID
    cutoff_row = (
        db.query(NarrativeLogDB.id)
        .order_by(NarrativeLogDB.id.asc())
        .offset(to_delete - 1)
        .limit(1)
        .first()
    )
    if cutoff_row is None:
        return 0

    deleted = (
        db.query(NarrativeLogDB)
        .filter(NarrativeLogDB.id <= cutoff_row[0])
        .delete(synchronize_session=False)
    )
    db.commit()
    logger.info("Archived %d narrative logs (kept %d)", deleted, retention_count)
    return deleted


def archive_engine_requests(
    db: Session,
    retention_count: int = DEFAULT_ENGINE_REQUEST_RETENTION,
) -> int:
    """Delete the oldest processed engine requests beyond the retention window.

    Returns the number of rows deleted.
    """
    total = (
        db.query(func.count(EngineRequestDB.id))
        .filter(EngineRequestDB.status == "processed")
        .scalar()
        or 0
    )
    if total <= retention_count:
        return 0

    to_delete = total - retention_count
    cutoff_row = (
        db.query(EngineRequestDB.id)
        .filter(EngineRequestDB.status == "processed")
        .order_by(EngineRequestDB.id.asc())
        .offset(to_delete - 1)
        .limit(1)
        .first()
    )
    if cutoff_row is None:
        return 0

    deleted = (
        db.query(EngineRequestDB)
        .filter(
            EngineRequestDB.id <= cutoff_row[0],
            EngineRequestDB.status == "processed",
        )
        .delete(synchronize_session=False)
    )
    db.commit()
    logger.info("Archived %d engine requests (kept %d)", deleted, retention_count)
    return deleted


def credit_tag_team_partners(db: Session) -> int:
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
        db.query(MatchParticipantDB)
        .filter(
            MatchParticipantDB.role == "competitor",
            MatchParticipantDB.is_winner.isnot(True),
            MatchParticipantDB.team == winning_team,
        )
        .update({MatchParticipantDB.is_winner: True}, synchronize_session=False)
    )
    db.commit()
    if updated:
        logger.info("Credited %d tag team partners with their match wins", updated)
    return updated


def run_full_maintenance(
    db: Session,
    narrative_retention: int = DEFAULT_NARRATIVE_RETENTION,
    engine_request_retention: int = DEFAULT_ENGINE_REQUEST_RETENTION,
) -> Dict[str, int]:
    """Run all maintenance tasks and return a summary of actions taken."""
    results = {}
    try:
        results["narrative_logs_deleted"] = archive_narrative_logs(
            db, narrative_retention
        )
    except Exception as e:
        logger.error("Narrative log archival failed: %s", e)
        db.rollback()
        results["narrative_logs_deleted"] = -1

    try:
        results["engine_requests_deleted"] = archive_engine_requests(
            db, engine_request_retention
        )
    except Exception as e:
        logger.error("Engine request archival failed: %s", e)
        db.rollback()
        results["engine_requests_deleted"] = -1

    try:
        results["tag_partner_wins_credited"] = credit_tag_team_partners(db)
    except Exception as e:
        logger.error("Tag partner win backfill failed: %s", e)
        db.rollback()
        results["tag_partner_wins_credited"] = -1

    return results


def get_table_stats(db: Session) -> Dict[str, Any]:
    """Return row counts for key tables (useful for monitoring)."""
    stats = {}
    for model, name in [
        (NarrativeLogDB, "narrative_logs"),
        (EngineRequestDB, "engine_requests"),
    ]:
        try:
            stats[name] = db.query(func.count(model.id)).scalar() or 0
        except Exception:
            stats[name] = -1

    # Game tables (may not exist if game service not used)
    try:
        from models.show_models import GameNarrativeLogDB

        stats["game_narrative_logs"] = (
            db.query(func.count(GameNarrativeLogDB.id)).scalar() or 0
        )
    except Exception:
        stats["game_narrative_logs"] = -1

    try:
        from models.show_models import ShowDB

        stats["shows"] = db.query(func.count(ShowDB.id)).scalar() or 0
    except Exception:
        stats["shows"] = -1

    try:
        from models.show_models import MatchDB

        stats["matches"] = db.query(func.count(MatchDB.id)).scalar() or 0
    except Exception:
        stats["matches"] = -1

    return stats
