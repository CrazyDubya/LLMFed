"""The eight moves a wrestler uses."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import moveset_service
from models.game_models import GameWrestlerDB

router = APIRouter(prefix="/game", tags=["game-movesets"])


class Move(BaseModel):
    move: str = Field(max_length=60)
    name: Optional[str] = Field(default=None, max_length=80)


class Moves(BaseModel):
    """All eight, or nothing to go back to the usual set."""
    moves: Optional[List[Move]] = Field(default=None, max_length=20)


def _wrestler(db: Session, user: TokenData, wrestler_id: str) -> GameWrestlerDB:
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    require_world_read_access(db, user, wrestler.world_id)
    return wrestler


@router.get("/wrestlers/{wrestler_id}/moves")
def api_moves(
    wrestler_id: str, current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    return moveset_service.view(db, _wrestler(db, current_user, wrestler_id), current_user.user_id)


@router.put("/wrestlers/{wrestler_id}/moves")
def api_change_moves(
    wrestler_id: str, body: Moves, current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    wrestler = _wrestler(db, current_user, wrestler_id)
    if not moveset_service.can_change(db, current_user.user_id, wrestler):
        raise HTTPException(status_code=403, detail="Only their player, or the promoter they're signed to, can change these.")
    with changing(db):
        moveset_service.change(db, wrestler, [m.model_dump() for m in body.moves] if body.moves is not None else None)
    return moveset_service.view(db, wrestler, current_user.user_id)
