"""Workload view: matches, minutes and injury risk for a promotion's roster."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import workload_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-workload"])


@router.get("/federations/{federation_id}/workload")
def api_workload(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Condition and risk are the promotion's own business, so only for whoever can read its books."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    world = db.get(WorldDB, fed.world_id)
    if world is None or not world.current_game_date:
        raise HTTPException(status_code=409, detail="This world has no date yet")
    return workload_service.workload(db, fed.id, world.current_game_date)
