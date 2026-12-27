"""The five-chapter campaign: how far you are, and the door to the next chapter."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import campaign_service
from models.core_models import WorldDB
from models.game_schemas import PlayerResponse

router = APIRouter(prefix="/game", tags=["game-campaign"])


class Company(BaseModel):
    """Who comes along. Left out, the most loyal do."""
    wrestler_ids: Optional[List[str]] = Field(default=None, max_length=10)


def _world(db: Session, user: TokenData, world_id: str) -> WorldDB:
    require_world_read_access(db, user, world_id)
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    return world


@router.get("/worlds/{world_id}/campaign")
def api_campaign(world_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The chapter this world is, the ones before it and who would follow you to the next."""
    return {"campaign": campaign_service.view(db, _world(db, current_user, world_id), current_user.user_id)}


@router.post("/worlds/{world_id}/campaign/next", response_model=PlayerResponse, status_code=201)
def api_next_chapter(world_id: str, body: Company, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> PlayerResponse:
    """Open the next chapter as a new world, or a lost one again."""
    world = _world(db, current_user, world_id)
    with changing(db):
        player = campaign_service.go_on(db, world, current_user.user_id, body.wrestler_ids)
    return PlayerResponse.model_validate(player)
