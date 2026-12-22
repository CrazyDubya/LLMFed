"""Financial statements: a promotion's profit and loss by quarter."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import finance_service
from models.game_models import GameFederationDB

router = APIRouter(prefix="/game", tags=["game-finance"])


@router.get("/federations/{federation_id}/statements")
def api_statements(federation_id: str, quarters: int = Query(default=4, ge=1, le=12),
                   current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The books are private: only whoever can read the promotion's books."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return finance_service.statements(db, fed, quarters)
