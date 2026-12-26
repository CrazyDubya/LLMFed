"""The world's business cycle: boom, slump or steady, for anyone in the world."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import business_cycle_service
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-business-cycle"])


@router.get("/worlds/{world_id}/business-cycle")
def api_business_cycle(world_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_read_access(db, current_user, world_id)
    return business_cycle_service.describe(world, world.current_game_date)


@router.get("/worlds/{world_id}/monthly-summary")
def api_monthly_summary(world_id: str, month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                        current_user: TokenData = Depends(get_current_user),
                        db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Last month in the world, or the month asked for. Public, like the results it is made of."""
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    from game_service import monthly_summary_service
    try:
        return monthly_summary_service.summary(
            db, world, month or monthly_summary_service.previous_month(world.current_game_date))
    except monthly_summary_service.SummaryError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/worlds/{world_id}/league-standings")
def api_league_standings(world_id: str, year: Optional[int] = Query(default=None, ge=1900, le=3000),
                         current_user: TokenData = Depends(get_current_user),
                         db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The league table for the player-run promotions: points, revenue rank (never the money), ratings, trophies."""
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_read_access(db, current_user, world_id)
    from game_service import league_season_service
    return league_season_service.standings(db, world, year)
