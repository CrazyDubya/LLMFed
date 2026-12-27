"""Booker for hire: see game_service.booker_service."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing
from api_gateway.security import TokenData, get_current_user
from game_service import booker_service
from game_service.live_show_service import narrative_logger
from game_service.world_service import get_player_for_user
from models.game_models import WorldDB

router = APIRouter(prefix="/game/worlds/{world_id}/booker", tags=["game-booker"])


class Promotion(BaseModel):
    federation_id: str


def _mine(db: Session, user: TokenData, world_id: str) -> WorldDB:
    """The world, for someone who plays in it. These are always about your own career, never anyone else's."""
    try:
        get_player_for_user(db, user.user_id, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail="World not found") from e
    return db.get(WorldDB, world_id)


@router.get("")
def api_career(world_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return booker_service.view(db, _mine(db, current_user, world_id), current_user.user_id)


@router.post("/apply")
def api_apply(world_id: str, body: Promotion, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _mine(db, current_user, world_id)
    with changing(db):
        booker_service.apply(db, world, current_user.user_id, body.federation_id)
    return booker_service.view(db, world, current_user.user_id)


@router.post("/accept")
def api_accept(world_id: str, body: Promotion, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _mine(db, current_user, world_id)
    with changing(db):
        booker_service.accept(db, world, current_user.user_id, body.federation_id, narrative_logger(db, world))
    return booker_service.view(db, world, current_user.user_id)


@router.post("/resign")
def api_resign(world_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _mine(db, current_user, world_id)
    with changing(db):
        booker_service.resign(db, world, current_user.user_id, narrative_logger(db, world))
    return booker_service.view(db, world, current_user.user_id)
