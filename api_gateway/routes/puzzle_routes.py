"""Booking puzzle of the day."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing
from api_gateway.security import TokenData, get_current_user
from game_service import puzzle_service

router = APIRouter(prefix="/game", tags=["game-puzzle"])


class Card(BaseModel):
    """Opener first, main event last, two wrestlers each."""
    card: List[List[str]] = Field(max_length=10)


@router.get("/puzzle")
def api_puzzle(current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return puzzle_service.view(db, current_user.user_id)


@router.post("/puzzle")
def api_play_puzzle(body: Card, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    with changing(db):
        puzzle_service.play(db, current_user.user_id, [m[:3] for m in body.card])
    return puzzle_service.view(db, current_user.user_id)
