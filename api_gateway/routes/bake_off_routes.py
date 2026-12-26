"""The booker bake-off: AI bookers play the same quarter with your promotion, in private copies."""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import bake_off_service as bake_off
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-bake-off"])


class BakeOffStart(BaseModel):
    bookers: Optional[List[Literal["workrate", "entertainment", "storyline", "hardcore"]]] = Field(
        default=None, description="Which bookers compete; all four when left out.")


def _fed(db: Session, federation_id: str) -> GameFederationDB:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    return fed


@router.get("/federations/{federation_id}/bake-off")
def api_bake_off(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The bookers, the bake-off that's running and the last finished scoreboard."""
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return bake_off.view(db, fed)


@router.post("/federations/{federation_id}/bake-off", status_code=202)
def api_start_bake_off(federation_id: str, body: BakeOffStart = BakeOffStart(),
                       current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Start one in the background. Nothing in your world changes, and it costs no AI budget."""
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        bake_off.start(db, db.get(WorldDB, fed.world_id), fed, list(body.bookers) if body.bookers is not None else None)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return bake_off.view(db, fed)


@router.post("/federations/{federation_id}/bake-off/stop")
def api_stop_bake_off(federation_id: str, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        bake_off.stop(federation_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return bake_off.view(db, fed)
