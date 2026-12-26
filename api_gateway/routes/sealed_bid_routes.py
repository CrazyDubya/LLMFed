"""Sealed-bid night in a league: who's on the block, and your one envelope."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import sealed_bid_service

router = APIRouter(prefix="/game", tags=["game-sealed-bids"])


class Envelope(BaseModel):
    salary: float = Field(ge=100, le=1_000_000, allow_inf_nan=False)
    weeks: int = Field(default=sealed_bid_service.WEEKS_USUAL, ge=sealed_bid_service.WEEKS_MIN, le=sealed_bid_service.WEEKS_MAX)


@router.get("/federations/{federation_id}/sealed-bids")
def api_sealed_bids(federation_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Stars whose next deal is settled in one night, with only your own bid shown."""
    world, _fed = own_promotion(db, current_user, federation_id)
    return sealed_bid_service.view(db, world, federation_id)


@router.put("/federations/{federation_id}/sealed-bids/{wrestler_id}")
def api_bid(federation_id: str, wrestler_id: str, body: Envelope, current_user: TokenData = Depends(get_current_user),
            db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Hand in your envelope, or swap it before the night."""
    world, _fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        sealed_bid_service.bid(db, world, federation_id, wrestler_id, body.salary, body.weeks)
    return sealed_bid_service.view(db, world, federation_id)


@router.delete("/federations/{federation_id}/sealed-bids/{wrestler_id}")
def api_withdraw_bid(federation_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Take your envelope back."""
    world, _fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        sealed_bid_service.withdraw(db, world, federation_id, wrestler_id)
    return sealed_bid_service.view(db, world, federation_id)
