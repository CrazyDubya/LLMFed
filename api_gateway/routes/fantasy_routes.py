"""Fantasy teams: draft five wrestlers for the year and follow the table."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import can_read_world, changing
from api_gateway.security import TokenData, get_current_user
from game_service import fantasy_service as fantasy
from game_service import invite_service
from game_service.world_service import lock_world_for_tick
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-fantasy"])


class Draft(BaseModel):
    wrestler_ids: List[str] = Field(max_length=10)
    name: Optional[str] = Field(default=None, max_length=40)


class Swap(BaseModel):
    out: str = Field(max_length=64)
    into: str = Field(max_length=64)


def _world(db: Session, user: TokenData, world_id: str) -> WorldDB:
    """Players and watchers. Anyone else gets 404, as if the world weren't there."""
    world = db.get(WorldDB, world_id)
    if world is None or not (can_read_world(db, user, world_id) or invite_service.is_watching(db, world_id, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


@router.get("/worlds/{world_id}/fantasy")
def api_fantasy(world_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return fantasy.view(db, _world(db, current_user, world_id), current_user.user_id)


@router.put("/worlds/{world_id}/fantasy")
def api_draft(world_id: str, body: Draft, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _world(db, current_user, world_id)
    with changing(db):
        lock_world_for_tick(db, world_id)  # two people drafting at once both keep their team
        fantasy.draft(db, world, current_user.user_id, body.wrestler_ids, body.name)
    return fantasy.view(db, world, current_user.user_id)


@router.post("/worlds/{world_id}/fantasy/swap")
def api_swap(world_id: str, body: Swap, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _world(db, current_user, world_id)
    with changing(db):
        lock_world_for_tick(db, world_id)
        fantasy.swap(db, world, current_user.user_id, body.out, body.into)
    return fantasy.view(db, world, current_user.user_id)
