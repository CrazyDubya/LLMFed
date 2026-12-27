"""Scout a rival's show: who you can send, where, and what they came back with."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import show_scout_service

router = APIRouter(prefix="/game", tags=["game-show-scouts"])


class Trip(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)
    wrestler_id: str = Field(min_length=1, max_length=64)


@router.get("/federations/{federation_id}/show-scouts")
def api_show_scouts(federation_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Rival shows in the next two weeks, who could go, and past reports."""
    world, _fed = own_promotion(db, current_user, federation_id)
    return show_scout_service.view(db, world, federation_id)


@router.post("/federations/{federation_id}/show-scouts")
def api_send_scout(federation_id: str, body: Trip, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Put one of your people in the crowd at a rival's show."""
    world, _fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        show_scout_service.send(db, world, federation_id, body.show_id, body.wrestler_id)
    return show_scout_service.view(db, world, federation_id)
