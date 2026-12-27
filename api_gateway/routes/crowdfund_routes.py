"""Crowdfunded cards: see game_service.crowdfund_service."""

from typing import Any, Dict, List, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import crowdfund_service

router = APIRouter(prefix="/game/federations/{federation_id}/crowdfund", tags=["game-crowdfund"])


class Card(BaseModel):
    matches: List[List[str]] = Field(max_length=3)


class Campaign(Card):
    aim: Literal["modest", "fair", "bold"]


@router.get("")
def api_campaign(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return crowdfund_service.view(db, *own_promotion(db, current_user, federation_id))


@router.post("/quote")
def api_quote(federation_id: str, body: Card, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, int]:
    """What the three targets would be for this card. Changes nothing."""
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        return crowdfund_service.quote(db, world, fed, body.matches)


@router.post("")
def api_start(federation_id: str, body: Campaign, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        crowdfund_service.start(db, world, fed, body.matches, body.aim)
    return crowdfund_service.view(db, world, fed)
