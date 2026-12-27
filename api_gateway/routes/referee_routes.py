"""A promotion's referees and the kind of referee each one is."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import referee_service
from models.game_models import GameFederationDB

router = APIRouter(prefix="/game", tags=["game-referees"])


@router.get("/federations/{federation_id}/referees")
def api_referees(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Referees are on TV, so anyone who can see the world can see them. The first look makes the roster."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_world_read_access(db, current_user, fed.world_id)
    out = referee_service.listing(db, fed)
    db.commit()
    return out
