"""Who sells the merch: a promotion's top sellers and what it pays them. Its promoter only."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import merch_service
from game_service.world_service import get_federation
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-merch"])


@router.get("/federations/{federation_id}/merch")
def api_merch(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Top merch sellers over the last three months and this month's take."""
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    world = db.get(WorldDB, federation.world_id)
    return merch_service.report(db, federation, world.current_game_date)
