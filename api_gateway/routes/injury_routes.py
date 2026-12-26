"""The promoter's call on an injured wrestler: rest them, rush them back, or write them off TV."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import injuries, intent_service
from game_service.live_show_service import narrative_logger
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import GameWrestlerDB

router = APIRouter(prefix="/game", tags=["game-injuries"])


class InjuryPlan(BaseModel):
    plan: Literal["rest", "rush", "write_off"]
    blamed_id: Optional[str] = None


@router.post("/federations/{federation_id}/injuries/{wrestler_id}")
def api_injury_plan(
    federation_id: str,
    wrestler_id: str,
    data: InjuryPlan,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Decide how an injured wrestler on your roster is handled. Their promoter only."""
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    world = lock_world_for_tick(db, federation.world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if (wrestler is None or wrestler.world_id != world.id
            or intent_service.active_federation_id(db, world.id, wrestler.id) != federation_id):
        raise HTTPException(status_code=404, detail="Wrestler not found on this roster")
    blamed = None
    if data.blamed_id:
        blamed = db.get(GameWrestlerDB, data.blamed_id)
        if (blamed is None or blamed.world_id != world.id
                or intent_service.active_federation_id(db, world.id, blamed.id) != federation_id):
            raise HTTPException(status_code=404, detail="Wrestler to blame not found on this roster")
    log_event = narrative_logger(db, world)
    try:
        if data.plan == "rush":
            injury = injuries.rush_back(db, world, wrestler, log_event)
        elif data.plan == "write_off":
            injury = injuries.write_off(db, world, wrestler, federation_id, blamed, log_event)
        else:
            injury = injuries.rest(world, wrestler, log_event)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return {
        "wrestler_id": wrestler.id,
        "is_injured": wrestler.is_injured,
        "injury_return_date": wrestler.injury_return_date,
        "condition": wrestler.condition,
        "injury": injury,
        "summary": injuries.describe(injury),
    }
