from sqlalchemy.ext.asyncio import AsyncSession
"""Analytics API routes — aggregation endpoints for the dashboard."""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from agent_service.database import get_db
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import get_current_user, TokenData

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game/analytics", tags=["analytics"])


@router.get("/world/{world_id}/summary")
async def api_world_summary(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get high-level world summary statistics."""
    from game_service.analytics_service import world_summary
    return await world_summary(db, world_id)


@router.get("/world/{world_id}/wrestler/{wrestler_id}")
async def api_wrestler_performance(
    world_id: str,
    wrestler_id: str,
    limit: int = Query(50, ge=1, le=200),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get wrestler performance analytics."""
    from game_service.analytics_service import wrestler_performance
    performance = await wrestler_performance(db, world_id, wrestler_id, limit)
    if performance is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    return performance


@router.get("/world/{world_id}/federation/{federation_id}")
async def api_federation_health(
    world_id: str,
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get federation health metrics, including its balance. Not for rivals or outsiders."""
    await require_federation_read_access(db, current_user, world_id, federation_id)
    from game_service.analytics_service import federation_health
    health = await federation_health(db, world_id, federation_id)
    if health is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    return health


@router.get("/world/{world_id}/match-quality")
async def api_match_quality(
    world_id: str,
    federation_id: Optional[str] = Query(None),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get match rating distribution."""
    from game_service.analytics_service import match_quality_distribution
    return await match_quality_distribution(db, world_id, federation_id)


@router.get("/world/{world_id}/head-to-head")
async def api_head_to_head(
    world_id: str,
    wrestler_a: str = Query(..., alias="a"),
    wrestler_b: str = Query(..., alias="b"),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get head-to-head comparison between two wrestlers."""
    from game_service.analytics_service import head_to_head
    return await head_to_head(db, world_id, wrestler_a, wrestler_b)


@router.get("/llm-usage")
def api_llm_usage(current_user: TokenData = Depends(get_current_user)):
    """Get LLM cost/usage summary (API calls, total cost, budget remaining)."""
    from game_service.analytics_service import llm_usage_summary
    return llm_usage_summary()


@router.get("/world/{world_id}/leaderboard")
async def api_leaderboard(
    world_id: str,
    metric: str = Query("win_rate", description="Sort by: win_rate, avg_match_rating, total_matches, wins"),
    limit: int = Query(10, ge=1, le=50),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get top performers leaderboard."""
    from game_service.analytics_service import top_performers
    return await top_performers(db, world_id, metric, limit)
