"""The Cup: the yearly tournament between every promotion in the world."""

from typing import Any, Dict, List, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import cup_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-cup"])


class CupEntry(BaseModel):
    gender: Literal["male", "female"]
    wrestler_ids: List[str] = Field(max_length=8)


def _fed(db: Session, federation_id: str) -> GameFederationDB:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    return fed


@router.get("/federations/{federation_id}/cup")
def api_cup(federation_id: str, current_user: TokenData = Depends(get_current_user),
            db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """This year's Cup, past winners, and your own entries while they're open."""
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return cup_service.view(db, db.get(WorldDB, fed.world_id), federation_id)


@router.put("/federations/{federation_id}/cup")
def api_enter_cup(federation_id: str, body: CupEntry, current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Pick who you send in one division. Anyone you leave out is filled in for you."""
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    world = db.get(WorldDB, fed.world_id)
    try:
        cup_service.enter(db, world, federation_id, body.gender, body.wrestler_ids)
    except cup_service.CupError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return cup_service.view(db, world, federation_id)
