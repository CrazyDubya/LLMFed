"""Repackage a wrestler on your roster with a new name and character."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import repackage_service
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import GameNarrativeLogDB, GameWrestlerDB

router = APIRouter(prefix="/game", tags=["game-repackage"])


class Repackage(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    alignment: Literal["face", "heel", "tweener"]
    archetype: Optional[str] = Field(default=None, max_length=40)


@router.post("/federations/{federation_id}/wrestlers/{wrestler_id}/repackage")
def api_repackage(federation_id: str, wrestler_id: str, data: Repackage,
                  current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Their promoter only."""
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    world = lock_world_for_tick(db, fed.world_id)
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if world is None or wrestler is None or wrestler.world_id != world.id:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    def log_event(event_type, description, involved=None, importance=5):
        db.add(GameNarrativeLogDB(world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
                                  event_type=event_type, description=description,
                                  involved_entities=involved or [], importance=importance))

    try:
        result = repackage_service.repackage(db, world, fed, wrestler, name=data.name, alignment=data.alignment,
                                             archetype=data.archetype, log_event=log_event)
    except repackage_service.RepackageError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return result
