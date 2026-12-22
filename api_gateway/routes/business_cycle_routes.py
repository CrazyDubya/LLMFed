"""The world's business cycle: boom, slump or steady, for anyone in the world."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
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
