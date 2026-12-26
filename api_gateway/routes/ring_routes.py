"""Choose the ring your promotion wrestles in."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import ring_service

router = APIRouter(prefix="/game", tags=["game-rings"])


class RingChoice(BaseModel):
    ring: str = Field(max_length=20)


@router.get("/federations/{federation_id}/ring")
def api_rings(federation_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The rings, and who on your roster each one suits."""
    world, _fed = own_promotion(db, current_user, federation_id)
    return ring_service.view(db, world, federation_id)


@router.put("/federations/{federation_id}/ring")
def api_choose_ring(federation_id: str, body: RingChoice, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Change your ring."""
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        ring_service.choose(db, world, fed, body.ring)
    return ring_service.view(db, world, federation_id)
