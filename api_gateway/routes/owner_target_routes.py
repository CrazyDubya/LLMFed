"""The board's quarterly targets for a player-run promotion."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import owner_target_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-owner-targets"])

Target = Literal["rating", "fill", "money"]


class Argument(BaseModel):
    harder: Target  # the target the board makes harder
    trade_away: Optional[Target] = None  # dropped in exchange; without it the harder target pays double


@router.get("/federations/{federation_id}/owner-targets")
def api_owner_targets(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """This quarter's targets and progress, and how the last quarters were graded. Federation readers only."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    world = db.get(WorldDB, fed.world_id)
    data = owner_target_service.view(db, fed, world.current_game_date)
    db.commit()  # a new quarter's targets are set on first read
    return data


@router.post("/federations/{federation_id}/owner-targets/argue")
def api_argue(
    federation_id: str,
    data: Argument,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Early in the quarter: take a harder target for double its bonus, or to have another one dropped."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    today = db.get(WorldDB, fed.world_id).current_game_date
    try:
        owner_target_service.argue(db, fed, today, data.harder, data.trade_away)
    except ValueError as error:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(error)) from error
    db.commit()
    return owner_target_service.view(db, fed, today)
