"""A promotion's TV ratings over time."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import ratings_history_service
from models.game_models import GameFederationDB

router = APIRouter(prefix="/game", tags=["game-ratings-history"])


@router.get("/federations/{federation_id}/ratings-history")
def api_ratings_history(federation_id: str, limit: int = Query(default=26, ge=1, le=104),
                        current_user: TokenData = Depends(get_current_user),
                        db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """For whoever can read the promotion's books, like the business office."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return ratings_history_service.history(db, fed, limit)
