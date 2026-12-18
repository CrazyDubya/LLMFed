"""
Analytics Service — aggregation and data analysis for the wrestling simulation.

Provides backend analytics endpoints for wrestler performance, federation health,
match quality trends, storyline heat, and head-to-head comparisons.
"""

import logging
import math
from typing import Dict, Any, List, Optional

from sqlalchemy import Integer, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def wrestler_performance(
    db: AsyncSession,
    world_id: str,
    wrestler_id: str,
    limit: int = 50,
) -> Optional[Dict[str, Any]]:
    """Get a wrestler's performance over time (recent matches, win rate, ratings)."""
    from models.show_models import MatchDB, MatchParticipantDB
    from models.game_models import GameWrestlerDB

    wrestler = (await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id == wrestler_id, GameWrestlerDB.world_id == world_id))).first()
    if not wrestler:
        return None

    # Recent match history
    participations = (
        list((await db.execute(select(MatchParticipantDB, MatchDB).join(MatchDB, MatchParticipantDB.match_id == MatchDB.id).where(MatchParticipantDB.wrestler_id == wrestler_id, MatchDB.world_id == world_id, MatchDB.is_completed).order_by(MatchDB.created_at.desc()).limit(limit))).all())
    )

    matches = []
    wins = 0
    draws = 0
    ratings = []
    for part, match in participations:
        if match.winner_id is None:
            result = "draw"
            draws += 1
        elif part.is_winner:
            result = "win"
            wins += 1
        else:
            result = "loss"
        if match.match_rating:
            ratings.append(match.match_rating)
        matches.append({
            "match_id": match.id,
            "match_type": match.match_type,
            "result": result,
            "rating": match.match_rating,
            "crowd_heat": match.crowd_heat,
        })

    total = len(matches)
    return {
        "wrestler_id": wrestler_id,
        "name": wrestler.name,
        "total_matches": total,
        "wins": wins,
        "losses": total - wins - draws,
        "draws": draws,
        "win_rate": round(wins / total, 3) if total > 0 else 0.0,
        "avg_match_rating": round(sum(ratings) / len(ratings), 2) if ratings else 0.0,
        "best_match_rating": max(ratings) if ratings else 0.0,
        "recent_matches": matches[:10],
    }


async def federation_health(
    db: AsyncSession,
    world_id: str,
    federation_id: str,
) -> Optional[Dict[str, Any]]:
    """Get federation health metrics: roster size, show quality, finances."""
    from models.game_models import GameFederationDB, ContractDB
    from models.show_models import ShowDB

    fed = (await db.scalars(select(GameFederationDB).where(GameFederationDB.id == federation_id, GameFederationDB.world_id == world_id))).first()
    if not fed:
        return None

    # Roster size
    roster_count = await db.scalar(select(func.count(ContractDB.id)).where(ContractDB.federation_id == federation_id, ContractDB.world_id == world_id, ContractDB.status == "active")) or 0

    shows_completed, avg_show_rating, avg_tv_rating, avg_gate_revenue, total_gate_revenue = (await db.execute(select(func.count(ShowDB.id), func.avg(func.nullif(ShowDB.overall_rating, 0)), func.avg(func.nullif(ShowDB.tv_rating, 0)), func.avg(func.nullif(ShowDB.gate_revenue, 0)), func.sum(ShowDB.gate_revenue)).where(ShowDB.federation_id == federation_id, ShowDB.world_id == world_id, ShowDB.is_completed))).one()

    return {
        "federation_id": federation_id,
        "name": fed.name,
        "roster_count": roster_count,
        "balance": fed.budget,
        "shows_completed": shows_completed,
        "avg_show_rating": round(avg_show_rating or 0.0, 2),
        "avg_tv_rating": round(avg_tv_rating or 0.0, 2),
        "avg_gate_revenue": round(avg_gate_revenue or 0.0, 0),
        "total_gate_revenue": round(total_gate_revenue or 0.0, 0),
    }


async def match_quality_distribution(
    db: AsyncSession,
    world_id: str,
    federation_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Match rating distribution (star rating histogram)."""
    from models.show_models import MatchDB, ShowDB, ShowSegmentDB

    rating = MatchDB.match_rating
    stmt = select(rating).where(
        MatchDB.world_id == world_id,
        rating.isnot(None),
    )
    if federation_id:
        # Matches don't carry a federation_id directly — join through the
        # show segment that books them to reach the owning show's federation.
        stmt = (
            stmt
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .where(ShowDB.federation_id == federation_id)
        )

    doubled = rating * 2
    integer = cast(doubled, Integer)
    # A float-to-integer cast may round or truncate depending on the database.
    lower = integer - case((integer > doubled, 1), else_=0)
    fraction = doubled - lower
    bucket = (lower + case(
        (fraction < 0.5, 0),
        (fraction > 0.5, 1),
        else_=func.abs(lower % 2),
    )).label("rating_bucket")
    groups = (await db.execute(
        stmt.with_only_columns(
            bucket, func.count(), func.sum(rating), func.min(rating), func.max(rating),
        ).group_by(bucket)
    )).all()

    if not groups:
        return {"total_matches": 0, "distribution": {}}

    total = sum(count for _, count, _, _, _ in groups)
    average = math.fsum(subtotal for _, _, subtotal, _, _ in groups) / total
    minimum = min(low for _, _, _, low, _ in groups)
    maximum = max(high for _, _, _, _, high in groups)
    buckets = {f"{bucket / 2:.1f}": count for bucket, count, _, _, _ in groups}

    # Neither SQL SUM nor regrouping floats guarantees Python sum's rounding.
    # Only stream ratings when accumulated error could change the displayed cent.
    error = 4 * total * math.ulp(1.0) * max(abs(minimum), abs(maximum))
    if round(average - error, 2) != round(average + error, 2):
        stream_result = await db.stream(stmt.execution_options(yield_per=1000))
        running_sum = 0.0
        async for (value,) in stream_result:
            running_sum += value
        average = running_sum / total

    return {
        "total_matches": total,
        "avg_rating": round(average, 2),
        "min_rating": round(minimum, 2),
        "max_rating": round(maximum, 2),
        "distribution": dict(sorted(buckets.items())),
    }


async def head_to_head(
    db: AsyncSession,
    world_id: str,
    wrestler_a_id: str,
    wrestler_b_id: str,
) -> Dict[str, Any]:
    """Head-to-head comparison between two wrestlers."""
    from models.show_models import MatchDB, MatchParticipantDB

    a_matches = select(MatchParticipantDB.match_id).where(MatchParticipantDB.wrestler_id == wrestler_a_id)
    b_matches = select(MatchParticipantDB.match_id).where(MatchParticipantDB.wrestler_id == wrestler_b_id)

    rating = func.nullif(MatchDB.match_rating, 0)
    winner = MatchDB.winner_id
    a_credited = (winner == wrestler_a_id) | MatchDB.id.in_(a_matches.where(MatchParticipantDB.is_winner))
    b_credited = (winner == wrestler_b_id) | MatchDB.id.in_(b_matches.where(MatchParticipantDB.is_winner))
    total_matches, a_wins, b_wins, draws, other_wins, avg_rating, best_rating = (
        (await db.execute(select(func.count(MatchDB.id), func.count(case((winner.isnot(None) & a_credited, 1))), func.count(case((winner.isnot(None) & b_credited, 1))), func.count(case((winner.is_(None), 1))), func.count(case((winner.isnot(None) & ~a_credited & ~b_credited, 1))), func.avg(rating), func.max(rating)).where(MatchDB.id.in_(a_matches), MatchDB.id.in_(b_matches), MatchDB.world_id == world_id, MatchDB.is_completed))).one()
    )

    return {
        "wrestler_a_id": wrestler_a_id,
        "wrestler_b_id": wrestler_b_id,
        "total_matches": total_matches,
        "a_wins": a_wins,
        "b_wins": b_wins if wrestler_a_id != wrestler_b_id else 0,
        "draws": draws,
        "other_wins": other_wins,
        "avg_match_rating": round(avg_rating or 0.0, 2),
        "best_match_rating": best_rating or 0.0,
    }


def llm_usage_summary() -> Dict[str, Any]:
    """Return LLM cost/usage summary from the LLM abstraction budget tracker.

    This gives operators visibility into API costs and call volumes.
    """
    try:
        from llm_abstraction.provider import get_llm
        llm = get_llm()
        return llm.get_budget_summary()
    except Exception as e:
        logger.warning("Could not retrieve LLM budget summary: %s", e)
        return {"error": str(e), "total_cost": 0, "total_calls": 0}


async def top_performers(
    db: AsyncSession,
    world_id: str,
    metric: str = "win_rate",
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Return top-N wrestlers by a chosen metric (win_rate, avg_rating, matches)."""
    from models.show_models import MatchDB, MatchParticipantDB
    from models.game_models import GameWrestlerDB

    wrestlers = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world_id))).all())

    is_win = MatchDB.winner_id.isnot(None) & MatchParticipantDB.is_winner
    stats = (
        list((await db.execute(select(MatchParticipantDB.wrestler_id, func.count(MatchParticipantDB.id), func.count(case((is_win, 1))), func.avg(func.nullif(MatchDB.match_rating, 0))).join(MatchDB, MatchParticipantDB.match_id == MatchDB.id).where(MatchDB.world_id == world_id, MatchDB.is_completed).group_by(MatchParticipantDB.wrestler_id))).all())
    )
    stats_by_wrestler = {wrestler_id: row for wrestler_id, *row in stats}

    leaderboard = []
    for w in wrestlers:
        row = stats_by_wrestler.get(w.id)
        if row is None:
            continue
        total, wins, avg_rating = row
        leaderboard.append({
            "wrestler_id": w.id,
            "name": w.name,
            "total_matches": total,
            "wins": wins,
            "win_rate": round(wins / total, 3),
            "avg_match_rating": round(avg_rating, 2) if avg_rating is not None else 0.0,
        })

    # Sort by requested metric
    sort_key = metric if metric in ("win_rate", "avg_match_rating", "total_matches", "wins") else "win_rate"
    leaderboard.sort(key=lambda x: x.get(sort_key, 0), reverse=True)
    return leaderboard[:limit]


async def world_summary(
    db: AsyncSession,
    world_id: str,
) -> Dict[str, Any]:
    """High-level summary stats for a world."""
    from models.game_models import (
        WorldDB, GameFederationDB, GameWrestlerDB, ContractDB,
    )
    from models.show_models import ShowDB, MatchDB
    from models.social_models import StorylineDB

    world = await db.get(WorldDB, world_id)
    if not world:
        return {"error": "World not found"}

    return {
        "world_id": world_id,
        "name": world.name,
        "game_date": getattr(world, "current_game_date", "?"),
        "tick": getattr(world, "current_tick", 0),
        "federations": await db.scalar(select(func.count(GameFederationDB.id)).where(GameFederationDB.world_id == world_id)) or 0,
        "wrestlers": await db.scalar(select(func.count(GameWrestlerDB.id)).where(GameWrestlerDB.world_id == world_id)) or 0,
        "active_contracts": await db.scalar(select(func.count(ContractDB.id)).where(ContractDB.world_id == world_id, ContractDB.status == "active")) or 0,
        "shows_completed": await db.scalar(select(func.count(ShowDB.id)).where(ShowDB.world_id == world_id, ShowDB.is_completed)) or 0,
        "total_matches": await db.scalar(select(func.count(MatchDB.id)).where(MatchDB.world_id == world_id)) or 0,
        "active_storylines": await db.scalar(select(func.count(StorylineDB.id)).where(StorylineDB.world_id == world_id, StorylineDB.status == "active")) or 0,
    }
