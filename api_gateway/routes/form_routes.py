"""Form guide: the last five results of every wrestler on a promotion's roster."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from game_service import form_service
from models.game_models import GameFederationDB

router = APIRouter(prefix="/game", tags=["game-form"])


@router.get("/federations/{federation_id}/form")
def api_form(federation_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Results are public, like the roster they sit beside."""
    if db.get(GameFederationDB, federation_id) is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    return form_service.federation_form(db, federation_id)
