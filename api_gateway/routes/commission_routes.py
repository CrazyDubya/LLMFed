"""The athletic commission: the rules where a show is, a doctor at ringside and a lost licence."""

from typing import Any, Dict, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import commission_service as commission
from game_service import crowd_memory_service
from models.game_models import GameFederationDB, ShowDB, WorldDB

router = APIRouter(prefix="/game/shows/{show_id}/commission", tags=["game-commission"])


class Doctor(BaseModel):
    doctor: bool


def _own_show(db: Session, user: TokenData, show_id: str) -> Tuple[WorldDB, ShowDB, GameFederationDB]:
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    world, fed = own_promotion(db, user, show.federation_id)
    return world, show, fed


@router.get("")
def api_commission(show_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return commission.view(db, *_own_show(db, current_user, show_id))


@router.put("")
def api_doctor(show_id: str, body: Doctor, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, show, fed = _own_show(db, current_user, show_id)
    with changing(db):
        commission.hire_doctor(db, show, body.doctor)
    return commission.view(db, world, show, fed)


@router.post("/licence")
def api_buy_back(show_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Buy back a lost licence in the region this show is in."""
    world, show, fed = _own_show(db, current_user, show_id)
    with changing(db):
        commission.buy_back(db, world, fed, crowd_memory_service.market_of(show, fed) or "")
    return commission.view(db, world, show, fed)
