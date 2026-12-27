"""Manager fit: the best manager pairings for a promotion's unmanaged wrestlers."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import manager_fit_service
from models.game_models import GameFederationDB

router = APIRouter(prefix="/game", tags=["game-manager-fit"])


@router.get("/federations/{federation_id}/manager-fit")
def api_manager_fit(federation_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Uses mic skills, so only for whoever can read the promotion's books."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return manager_fit_service.fits(db, fed.id)
