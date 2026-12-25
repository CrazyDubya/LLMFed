"""Year in motion: the week-by-week race, for anyone who can see the world."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import motion_service

router = APIRouter(prefix="/game", tags=["game-motion"])


@router.get("/worlds/{world_id}/motion")
def api_motion(world_id: str, year: Optional[str] = Query(default=None, pattern=r"^\d{4}$"),
               current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The most popular wrestlers and the leading promotions, week by week through a year."""
    require_world_read_access(db, current_user, world_id)
    return motion_service.read(db, world_id, year)
