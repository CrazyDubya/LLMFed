"""
Analytics Service — aggregation and data analysis for the wrestling simulation.

Provides backend analytics endpoints for wrestler performance, federation health,
match quality trends, storyline heat, and head-to-head comparisons.
"""

import logging
import math
from typing import Dict, Any, List, Optional

from sqlalchemy import Integer, case, cast, func
from sqlalchemy.orm import Session

from game_service import lookups

logger = logging.getLogger(__name__)


def wrestler_performance(
    db: Session,
    world_id: str,
    wrestler_id: str,
    limit: int = 50,
) -> Optional[Dict[str, Any]]:
    """Get a wrestler's performance over time (recent matches, win rate, ratings)."""
    from models.show_models import MatchDB, MatchParticipantDB
    from models.game_models import GameWrestlerDB

    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
    ).first()
    if not wrestler:
        return None

    # Recent match history
    participations = (
        db.query(
            MatchParticipantDB.is_winner,
            MatchDB.id,
            MatchDB.match_type,
            MatchDB.winner_id,
            MatchDB.match_rating,
            MatchDB.crowd_heat,
        )
        .join(MatchDB, MatchParticipantDB.match_id == MatchDB.id)
        .filter(
            MatchParticipantDB.wrestler_id == wrestler_id,
            MatchDB.world_id == world_id,
            MatchDB.is_completed,
        )
        .order_by(MatchDB.created_at.desc())
        .limit(limit)
        .all()
    )

    matches = []
    wins = 0
    draws = 0
    ratings = []
    for is_winner, match_id, match_type, winner_id, match_rating, crowd_heat in participations:
        if winner_id is None:
            result = "draw"
            draws += 1
        elif is_winner:
            result = "win"
            wins += 1
        else:
            result = "loss"
        if match_rating:
            ratings.append(match_rating)
        matches.append({
            "match_id": match_id,
            "match_type": match_type,
            "result": result,
            "rating": match_rating,
            "crowd_heat": crowd_heat,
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


def federation_health(
    db: Session,
    world_id: str,
    federation_id: str,
) -> Optional[Dict[str, Any]]:
    """Get federation health metrics: roster size, show quality, finances."""
    from models.game_models import GameFederationDB, ContractDB
    from models.show_models import ShowDB

    fed = db.query(GameFederationDB).filter(
        GameFederationDB.id == federation_id,
        GameFederationDB.world_id == world_id,
    ).first()
    if not fed:
        return None

    # Roster size
    roster_count = db.query(func.count(ContractDB.id)).filter(
        ContractDB.federation_id == federation_id,
        ContractDB.world_id == world_id,
        ContractDB.status == "active",
    ).scalar() or 0

    shows_completed, avg_show_rating, avg_tv_rating, avg_gate_revenue, total_gate_revenue = db.query(
        func.count(ShowDB.id),
        func.avg(func.nullif(ShowDB.overall_rating, 0)),
        func.avg(func.nullif(ShowDB.tv_rating, 0)),
        func.avg(func.nullif(ShowDB.gate_revenue, 0)),
        func.sum(ShowDB.gate_revenue),
    ).filter(
        ShowDB.federation_id == federation_id,
        ShowDB.world_id == world_id,
        ShowDB.is_completed,
    ).one()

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


def match_quality_distribution(
    db: Session,
    world_id: str,
    federation_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Match rating distribution (star rating histogram)."""
    from models.show_models import MatchDB, ShowDB, ShowSegmentDB

    rating = MatchDB.match_rating
    query = db.query(rating).filter(
        MatchDB.world_id == world_id,
        rating.isnot(None),
    )
    if federation_id:
        # Matches don't carry a federation_id directly — join through the
        # show segment that books them to reach the owning show's federation.
        query = (
            query
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(ShowDB.federation_id == federation_id)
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
    groups = query.with_entities(
        bucket, func.count(), func.sum(rating), func.min(rating), func.max(rating),
    ).group_by(bucket).all()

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
        average = sum(value for (value,) in query.yield_per(1000)) / total

    return {
        "total_matches": total,
        "avg_rating": round(average, 2),
        "min_rating": round(minimum, 2),
        "max_rating": round(maximum, 2),
        "distribution": dict(sorted(buckets.items())),
    }


def head_to_head(
    db: Session,
    world_id: str,
    wrestler_a_id: str,
    wrestler_b_id: str,
) -> Dict[str, Any]:
    """Head-to-head comparison between two wrestlers."""
    from models.show_models import MatchDB, MatchParticipantDB

    a_matches = db.query(MatchParticipantDB.match_id).filter(MatchParticipantDB.wrestler_id == wrestler_a_id)
    b_matches = db.query(MatchParticipantDB.match_id).filter(MatchParticipantDB.wrestler_id == wrestler_b_id)

    rating = func.nullif(MatchDB.match_rating, 0)
    winner = MatchDB.winner_id
    a_credited = (winner == wrestler_a_id) | MatchDB.id.in_(a_matches.filter(MatchParticipantDB.is_winner))
    b_credited = (winner == wrestler_b_id) | MatchDB.id.in_(b_matches.filter(MatchParticipantDB.is_winner))
    total_matches, a_wins, b_wins, draws, other_wins, avg_rating, best_rating = (
        db.query(
            func.count(MatchDB.id),
            func.count(case((winner.isnot(None) & a_credited, 1))),
            func.count(case((winner.isnot(None) & b_credited, 1))),
            func.count(case((winner.is_(None), 1))),
            func.count(case((winner.isnot(None) & ~a_credited & ~b_credited, 1))),
            func.avg(rating),
            func.max(rating),
        )
        .filter(
            MatchDB.id.in_(a_matches),
            MatchDB.id.in_(b_matches),
            MatchDB.world_id == world_id,
            MatchDB.is_completed,
        )
        .one()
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


def top_performers(
    db: Session,
    world_id: str,
    metric: str = "win_rate",
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """Return top-N wrestlers by a chosen metric (win_rate, avg_rating, matches)."""
    from models.show_models import MatchDB, MatchParticipantDB
    from models.game_models import GameWrestlerDB

    wrestlers = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world_id
    ).all()

    is_win = MatchDB.winner_id.isnot(None) & MatchParticipantDB.is_winner
    stats = (
        db.query(
            MatchParticipantDB.wrestler_id,
            func.count(MatchParticipantDB.id),
            func.count(case((is_win, 1))),
            func.avg(func.nullif(MatchDB.match_rating, 0)),
        )
        .join(MatchDB, MatchParticipantDB.match_id == MatchDB.id)
        .filter(
            MatchDB.world_id == world_id,
            MatchDB.is_completed,
        )
        .group_by(MatchParticipantDB.wrestler_id)
        .all()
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


def world_summary(
    db: Session,
    world_id: str,
) -> Dict[str, Any]:
    """High-level summary stats for a world."""
    from models.game_models import (
        WorldDB, GameFederationDB, GameWrestlerDB, ContractDB,
    )
    from models.show_models import ShowDB, MatchDB
    from models.social_models import StorylineDB

    world = lookups.by_id(db, WorldDB, world_id)
    if not world:
        return {"error": "World not found"}

    return {
        "world_id": world_id,
        "name": world.name,
        "game_date": getattr(world, "current_game_date", "?"),
        "tick": getattr(world, "current_tick", 0),
        "federations": db.query(func.count(GameFederationDB.id)).filter(
            GameFederationDB.world_id == world_id
        ).scalar() or 0,
        "wrestlers": db.query(func.count(GameWrestlerDB.id)).filter(
            GameWrestlerDB.world_id == world_id
        ).scalar() or 0,
        "active_contracts": db.query(func.count(ContractDB.id)).filter(
            ContractDB.world_id == world_id, ContractDB.status == "active"
        ).scalar() or 0,
        "shows_completed": db.query(func.count(ShowDB.id)).filter(
            ShowDB.world_id == world_id, ShowDB.is_completed
        ).scalar() or 0,
        "total_matches": db.query(func.count(MatchDB.id)).filter(
            MatchDB.world_id == world_id
        ).scalar() or 0,
        "active_storylines": db.query(func.count(StorylineDB.id)).filter(
            StorylineDB.world_id == world_id, StorylineDB.status == "active"
        ).scalar() or 0,
    }
